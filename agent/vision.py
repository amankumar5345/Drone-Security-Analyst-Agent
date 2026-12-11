"""The agent's "slow brain": a vision-language model that looks at a keyframe and says what it sees.

The browser detector finds known object types on every frame (fast eyes). Every few seconds a
keyframe goes to a free vision-language model (Gemini, then Groq), which can name anything in view
and recognise situations no detector class covers: fire, smoke, a fight, a fall, a crash, a weapon,
climbing, flooding. It must answer in a fixed JSON shape with events from a fixed list; anything
else is dropped. A shared rate limit keeps the free quota safe across all viewers.

Configuration (server environment):
    GEMINI_API_KEY + GEMINI_VISION_MODEL (or GEMINI_MODEL; Flash models see images)
    GEMINI_VISION_FALLBACKS: other Flash models to try when that one is overloaded (comma-separated)
    OPENROUTER_API_KEY + OPENROUTER_VISION_MODEL (e.g. nvidia/nemotron-3.5-super-vl:free)
    VISION_ORDER: which provider is asked first (default openrouter,gemini,groq; only configured ones count)
    GROQ_API_KEY + GROQ_VISION_MODEL (a vision-capable model id from the Groq console)
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time

from agent.config import env
from agent.providers import Provider, _loads

EVENT_TYPES = {
    # type: (severity, plain name)
    "fire": ("CRITICAL", "fire"), "explosion": ("CRITICAL", "an explosion"), "smoke": ("HIGH", "smoke"),
    "weapon": ("HIGH", "a weapon"),
    "fight": ("HIGH", "a fight"), "fall": ("HIGH", "a person who has fallen"), "crash": ("HIGH", "a crash"),
    "medical": ("HIGH", "a medical emergency"), "flood": ("HIGH", "flooding"),
    "climbing": ("MEDIUM", "someone climbing a wall or fence"), "trespass": ("MEDIUM", "trespassing"),
    "vandalism": ("MEDIUM", "vandalism"), "theft": ("HIGH", "possible theft"),
    "suspicious_object": ("MEDIUM", "an unattended or suspicious object"), "crowd_panic": ("HIGH", "a crowd in panic"),
    "hazard": ("MEDIUM", "a hazard"), "wildlife": ("LOW", "a wild animal"), "other": ("LOW", "something unusual"),
}

PROMPT = """You are the camera analyst of a security drone. Look at the frame and answer with JSON only:
{"scene": "<one sentence: where this is and what is happening>",
 "vehicles": <how many cars, trucks, buses, vans, motorbikes or other road vehicles you can see, counting small,
              distant and parked ones; 0 if there are none>,
 "objects": [{"label": "<what it is, 1-4 words>", "box": [ymin, xmin, ymax, xmax]}],
 "events": [{"type": "<one of: %s>", "description": "<one short sentence of what you see>",
             "confidence": <0..1>, "box": [ymin, xmin, ymax, xmax]}]}
Boxes use 0-1000 coordinates of the image. List up to 15 notable objects of ANY kind (people,
vehicles, animals, tools, bags, fire, debris, structures that matter). Report an event only if you can
actually see it in this frame; ordinary traffic and people walking are not events. A person holding a
gun, rifle or knife IS a "weapon" event. Use "events": [] when nothing is wrong. Describe only what is
visible; do not guess intent. Never guess identities, faces or number plates."""

# object labels that mean a weapon is in view, even if the model did not report it as an event
WEAPON_WORDS = ("gun", "rifle", "pistol", "handgun", "firearm", "shotgun", "machine gun", "knife", "machete", "weapon",
                "sword", "axe")

log = logging.getLogger("vigil.vision")
_lock = threading.Lock()
_calls: list[float] = []


def providers() -> list[Provider]:
    by: dict[str, list[Provider]] = {"openrouter": [], "gemini": [], "groq": []}
    if env("OPENROUTER_API_KEY") and env("OPENROUTER_VISION_MODEL"):
        # reasoning is on by default for some vision models (Nemotron): off, so a look takes seconds
        p = _provider("openrouter", env("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
                      env("OPENROUTER_API_KEY"), env("OPENROUTER_VISION_MODEL"))
        p.extra_body = None if p.model in _plain else {"reasoning": {"enabled": False}}
        p.headers = {"X-Title": "Vigil drone security"}
        by["openrouter"].append(p)
    out = by["gemini"]
    gm = env("GEMINI_VISION_MODEL") or env("GEMINI_MODEL")
    if env("GEMINI_API_KEY") and gm:
        # the newest Flash model is often "overloaded" (503) on the free tier: fall back to older ones
        # (each model has its own free quota, so a used-up model does not stop the others)
        extra = (env("GEMINI_VISION_FALLBACKS", "gemini-3.7-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite") or "").split(",")
        for m in [gm] + [x.strip() for x in extra if x.strip() and x.strip() != gm]:
            out.append(_provider("gemini", env("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"),
                                 env("GEMINI_API_KEY"), m))
    if env("GROQ_API_KEY") and env("GROQ_VISION_MODEL"):
        by["groq"].append(_provider("groq", env("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
                                    env("GROQ_API_KEY"), env("GROQ_VISION_MODEL")))
    order = [x.strip() for x in (env("VISION_ORDER", "openrouter,gemini,groq") or "").split(",") if x.strip() in by]
    order += [k for k in by if k not in order]
    return [p for k in order for p in by[k]]


_cache: dict[tuple, Provider] = {}
_dead: dict[str, float] = {}          # model -> until when it is skipped (unknown model)
_cool: dict[str, tuple[float, str]] = {}   # model -> (until, why): its quota is used up
_plain: set[str] = set()              # models that refused the extra request fields
RETRY = (500, 502, 503, 504)          # busy: worth one retry. A 429 is a quota: retrying only spends more of it


class VisionWait(Exception):
    """Every vision model is resting (quota used up): try again in `seconds`."""
    def __init__(self, seconds: float, why: str):
        super().__init__(why)
        self.seconds, self.why = max(5.0, seconds), why


def _seconds_to_pacific_midnight() -> float:
    """Gemini's free daily quotas reset at midnight Pacific time."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    now = datetime.now(ZoneInfo("America/Los_Angeles"))
    return ((now + timedelta(days=1)).replace(hour=0, minute=0, second=5, microsecond=0) - now).total_seconds()


def _quota_wait(e: Exception, provider: str = "gemini") -> tuple[float, str]:
    """How long a 429 says to wait, and whether it is the daily limit or the per-minute one."""
    body = ""
    try:
        body = json.dumps(getattr(e, "body", None) or "") + (getattr(getattr(e, "response", None), "text", "") or "")
    except Exception:  # noqa: BLE001
        body = str(e)
    body += str(e)
    if re.search(r"PerDay|per[ -]day|daily", body, re.I):
        if provider == "openrouter":                   # OpenRouter's free daily limit resets at midnight UTC
            from datetime import datetime, timedelta, timezone
            now = datetime.now(timezone.utc)
            return ((now + timedelta(days=1)).replace(hour=0, minute=0, second=5, microsecond=0) - now).total_seconds(), \
                "daily free quota used up"
        return _seconds_to_pacific_midnight(), "daily free quota used up"
    m = re.search(r'retryDelay"?\s*[:=]\s*"?(\d+(?:\.\d+)?)s', body) or re.search(r"retry in (\d+(?:\.\d+)?)\s*s", body, re.I)
    return (float(m.group(1)) if m else 60.0), "per-minute free quota used up"


def _provider(name, base, key, model) -> Provider:
    k = (name, base, key, model)
    if k not in _cache:                 # keep clients (and their status) between calls
        _cache[k] = Provider(name, base, key, model, timeout=20)
    return _cache[k]


def status() -> list[dict]:
    now = time.time()
    out = []
    for p in providers():
        st = p.last_status
        if _cool.get(p.model, (0, ""))[0] > now:
            st = f"resting {int((_cool[p.model][0] - now) / 60)} min: {_cool[p.model][1]}"
        elif _dead.get(p.model, 0) > now:
            st = "not available on this key (404)"
        out.append({"name": p.name, "model": p.model, "status": st, "latency_ms": p.last_latency_ms})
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


def _weapon_backstop(out: dict) -> dict:
    """A model that lists "rifle" among the objects but no weapon event: add the event (70% sure)."""
    if any(e["type"] == "weapon" for e in out["events"]):
        return out
    for o in out["objects"]:
        lab = o["label"].lower()
        if any(w in lab for w in WEAPON_WORDS) and not any(x in lab for x in ("toy", "water gun", "nail gun", "glue gun")):
            out["events"].append({"type": "weapon", "description": f"A {o['label']} is visible.", "confidence": 0.7,
                                  "box": o.get("box")})
            break
    return out


def clean(raw: dict) -> dict:
    """Keep only what fits the contract; boxes become fractions [x, y, w, h]."""
    out = {"scene": str(raw.get("scene") or "")[:240], "objects": [], "events": []}
    try:                                   # the vehicle count is the check on the detector's cars (agent/scene.py)
        v = raw.get("vehicles")
        out["vehicles"] = None if v is None or isinstance(v, bool) else max(0, int(float(v)))
    except (TypeError, ValueError):
        out["vehicles"] = None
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
    return _weapon_backstop(out)


def look(image_data_url: str, context: str = "") -> dict:
    """Ask the vision model about one frame. Returns {scene, objects, events, model} or raises."""
    errors = []
    msgs = [{"role": "system", "content": PROMPT % ", ".join(EVENT_TYPES)},
            {"role": "user", "content": [{"type": "text", "text": context or "Frame from a drone video."},
                                         {"type": "image_url", "image_url": {"url": image_data_url}}]}]
    t0 = time.time()
    tried = False
    for p in providers():
        if _dead.get(p.model, 0) > time.time() or _cool.get(p.model, (0, ""))[0] > time.time():
            continue
        tried = True
        for attempt in (1, 2):
            if time.time() - t0 > 40:                   # the browser is waiting; give up on this frame
                break
            try:
                text = p.chat(msgs, json_mode=True, temperature=0.1)
                content = text.choices[0].message.content if hasattr(text, "choices") else text
                return {**clean(_loads(content)), "model": f"{p.name}:{p.model}"}
            except Exception as e:  # noqa: BLE001 — retry once if busy, then the next model
                code = getattr(e, "status_code", None)
                errors.append(f"{p.model}: {code or type(e).__name__}")
                if code == 400 and getattr(p, "extra_body", None) and attempt == 1:
                    p.extra_body = None                 # this provider does not take the extra fields: ask plainly
                    _plain.add(p.model)
                    continue
                if code == 404:                         # no such model on this key: skip it for six hours
                    _dead[p.model] = time.time() + 6 * 3600
                    break
                if code == 429:                         # quota: rest this model until Google says, try the next
                    wait, why = _quota_wait(e, p.name)
                    _cool[p.model] = (time.time() + wait, why)
                    p.last_status = f"429: {why}"
                    log.warning("vision model %s: %s, resting %.0f s", p.model, why, wait)
                    break
                if code in RETRY and attempt == 1:
                    time.sleep(1.5)
                    continue
                break
    resting = [_cool[p.model] for p in providers() if _cool.get(p.model, (0, ""))[0] > time.time()]
    usable = [p for p in providers() if _dead.get(p.model, 0) <= time.time() and _cool.get(p.model, (0, ""))[0] <= time.time()]
    if resting and not usable:                          # every model is resting: say when to come back
        until, why = min(resting)
        raise VisionWait(until - time.time(), why if all(r[1] == why for r in resting) else "free quotas used up")
    if not tried and not providers():
        raise RuntimeError("no vision model configured")
    raise RuntimeError("vision model unavailable (" + "; ".join(errors) + ")" if errors else "vision models not available on this key")
