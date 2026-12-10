"""The agent's "slow brain": a vision-language model that looks at a keyframe and says what it sees.

The browser detector finds known object types on every frame (fast eyes). Every few seconds a
keyframe goes to a free vision-language model (Gemini, then Groq), which can name anything in view
and recognise situations no detector class covers: fire, smoke, a fight, a fall, a crash, a weapon,
climbing, flooding. It must answer in a fixed JSON shape with events from a fixed list; anything
else is dropped. A shared rate limit keeps the free quota safe across all viewers.

Configuration (server environment):
    GEMINI_API_KEY + GEMINI_VISION_MODEL (or GEMINI_MODEL; Flash models see images)
    GROQ_API_KEY + GROQ_VISION_MODEL (a vision-capable model id from the Groq console)
"""
from __future__ import annotations

import threading
import time

from agent.config import env
from agent.providers import Provider, _loads

EVENT_TYPES = {
    # type: (severity, plain name)
    "fire": ("CRITICAL", "fire"), "smoke": ("HIGH", "smoke"), "weapon": ("HIGH", "a weapon"),
    "fight": ("HIGH", "a fight"), "fall": ("HIGH", "a person who has fallen"), "crash": ("HIGH", "a crash"),
    "medical": ("HIGH", "a medical emergency"), "flood": ("HIGH", "flooding"),
    "climbing": ("MEDIUM", "someone climbing a wall or fence"), "trespass": ("MEDIUM", "trespassing"),
    "vandalism": ("MEDIUM", "vandalism"), "theft": ("HIGH", "possible theft"),
    "suspicious_object": ("MEDIUM", "an unattended or suspicious object"), "crowd_panic": ("HIGH", "a crowd in panic"),
    "hazard": ("MEDIUM", "a hazard"), "wildlife": ("LOW", "a wild animal"), "other": ("LOW", "something unusual"),
}

PROMPT = """You are the camera analyst of a security drone. Look at the frame and answer with JSON only:
{"scene": "<one sentence: where this is and what is happening>",
 "objects": [{"label": "<what it is, 1-4 words>", "box": [ymin, xmin, ymax, xmax]}],
 "events": [{"type": "<one of: %s>", "description": "<one short sentence of what you see>",
             "confidence": <0..1>, "box": [ymin, xmin, ymax, xmax]}]}
Boxes use 0-1000 coordinates of the image. List up to 15 notable objects of ANY kind (people,
vehicles, animals, tools, bags, fire, debris, structures that matter). Report an event only if you can
actually see it in this frame; ordinary traffic and people walking are not events. Use "events": []
when nothing is wrong. Never guess identities, faces or number plates."""

_lock = threading.Lock()
_calls: list[float] = []


def providers() -> list[Provider]:
    out = []
    gm = env("GEMINI_VISION_MODEL") or env("GEMINI_MODEL")
    if env("GEMINI_API_KEY") and gm:
        out.append(Provider("gemini", env("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"),
                            env("GEMINI_API_KEY"), gm, timeout=25))
    if env("GROQ_API_KEY") and env("GROQ_VISION_MODEL"):
        out.append(Provider("groq", env("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
                            env("GROQ_API_KEY"), env("GROQ_VISION_MODEL"), timeout=25))
    return out


def available() -> bool:
    return bool(providers())


def per_minute() -> int:
    return int(env("VISION_PER_MINUTE", "10") or 10)


def take_slot() -> float:
    """0 if a call may go now, else seconds to wait (shared by every viewer of this server)."""
    with _lock:
        now = time.time()
        while _calls and now - _calls[0] > 60:
            _calls.pop(0)
        if len(_calls) >= per_minute():
            return round(60 - (now - _calls[0]), 1)
        _calls.append(now)
        return 0.0


def _box(b) -> list[float] | None:
    try:
        y0, x0, y1, x1 = (max(0.0, min(1000.0, float(v))) for v in b)
    except (TypeError, ValueError):
        return None
    if x1 <= x0 or y1 <= y0:
        return None
    return [x0 / 1000, y0 / 1000, (x1 - x0) / 1000, (y1 - y0) / 1000]      # x, y, w, h as fractions


def clean(raw: dict) -> dict:
    """Keep only what fits the contract; boxes become fractions [x, y, w, h]."""
    out = {"scene": str(raw.get("scene") or "")[:240], "objects": [], "events": []}
    for o in (raw.get("objects") or [])[:15]:
        if isinstance(o, dict) and o.get("label"):
            out["objects"].append({"label": str(o["label"])[:40], "box": _box(o.get("box"))})
    for e in (raw.get("events") or [])[:6]:
        if not isinstance(e, dict):
            continue
        typ = str(e.get("type", "")).lower().strip().replace(" ", "_")
        if typ not in EVENT_TYPES:
            typ = "other"
        try:
            conf = max(0.0, min(1.0, float(e.get("confidence", 0.5))))
        except (TypeError, ValueError):
            conf = 0.5
        out["events"].append({"type": typ, "description": str(e.get("description") or EVENT_TYPES[typ][1])[:200],
                              "confidence": round(conf, 2), "box": _box(e.get("box"))})
    return out


def look(image_data_url: str, context: str = "") -> dict:
    """Ask the vision model about one frame. Returns {scene, objects, events, model} or raises."""
    errors = []
    for p in providers():
        try:
            text = p.chat([{"role": "system", "content": PROMPT % ", ".join(EVENT_TYPES)},
                           {"role": "user", "content": [{"type": "text", "text": context or "Frame from a drone video."},
                                                        {"type": "image_url", "image_url": {"url": image_data_url}}]}],
                          json_mode=True, temperature=0.1)
            content = text.choices[0].message.content if hasattr(text, "choices") else text
            return {**clean(_loads(content)), "model": f"{p.name}:{p.model}"}
        except Exception as e:  # noqa: BLE001 — try the next provider
            errors.append(f"{p.name}: {type(e).__name__}")
    raise RuntimeError("vision model unavailable (" + "; ".join(errors) + ")" if errors else "no vision model configured")
