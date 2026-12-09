"""Meaning search over indexed frames: "anyone acting suspicious near the back".

Two engines, chosen automatically:
  * embeddings: if GEMINI_EMBED_MODEL is set (free tier), frames and the query are embedded
    and ranked by cosine similarity. Vectors are cached per text.
  * concepts:   otherwise, the query is expanded through a small security vocabulary
    (suspicious -> loitering, peering, climbing, hoodie, ladder ...) and frames are scored
    on their description, detections, zone, time and alerts. Free, instant, explainable.
"""
from __future__ import annotations

import math
import re

from agent import index
from agent.cache import JsonlCache
from agent.config import env, load_property
from agent.providers import get_chain

CONCEPTS = {
    "suspicious": ["loitering", "standing", "peering", "lingering", "climbing", "hoodie", "mask", "ladder", "crowbar", "running", "hiding", "pacing"],
    "intruder": ["climbing", "fence", "backyard", "shed", "restricted", "ladder", "running", "mask"],
    "break": ["climbing", "ladder", "crowbar", "lock", "shed", "fence"],
    "threat": ["loitering", "climbing", "smoke", "fire", "mask", "running"],
    "danger": ["smoke", "fire", "flames", "climbing"],
    "fire": ["smoke", "flames", "fire"],
    "delivery": ["courier", "parcel", "package", "van", "dhl", "amazon", "delivery"],
    "vehicle": ["car", "truck", "van", "pickup", "motorbike", "scooter", "sedan", "hatchback", "suv"],
    "car": ["car", "sedan", "hatchback", "suv", "innova", "swift", "creta"],
    "truck": ["truck", "pickup", "f150"],
    "person": ["person", "man", "woman", "people", "courier", "gardener"],
    "people": ["person", "man", "woman", "people", "courier", "gardener"],
    "someone": ["person", "man", "woman", "courier"],
    "visitor": ["person", "car", "van", "entering", "courier"],
    "animal": ["dog", "cat", "stray", "cow"],
    "back": ["backyard", "shed", "fence", "lawn"],
    "front": ["main gate", "front door", "driveway", "parking"],
    "gate": ["main gate", "gate"],
    "drone": ["battery", "telemetry", "geofence", "altitude"],
    "leaving": ["leaving", "exiting", "left"],
    "arriving": ["entering", "arrives", "pulls into", "spotted"],
}
STOP = {"the", "a", "an", "any", "anyone", "anything", "near", "at", "in", "on", "of", "show", "me", "find", "frames", "was",
        "were", "is", "are", "who", "what", "with", "and", "or", "to", "by", "acting", "looking", "something", "there", "all"}
NIGHT = {"night", "midnight", "late", "dark", "after hours"}


def _frame_text(f: dict, zone_label) -> str:
    dets = " ".join(" ".join(str(x) for x in (d.get("color"), d.get("make"), d.get("model"), d.get("subtype"), d.get("obj_class"),
                                                d.get("action"), " ".join(d.get("attributes") or [])) if x) for d in f["detections"])
    return f"{f['description'] or ''} {f.get('caption') or ''} {dets} {zone_label(f['zone'])}".lower()


def _concept_search(frames: list[dict], q: str, alert_frames: set[str], zone_label) -> list[dict]:
    words = [w for w in re.findall(r"[a-z0-9]+", q.lower()) if w not in STOP]
    terms: dict[str, tuple[float, str]] = {}
    for w in words:
        terms.setdefault(w, (1.0, w))
        for key, exp in CONCEPTS.items():
            if w == key or (len(w) > 4 and w.startswith(key[:5])):
                for e in exp:
                    terms.setdefault(e, (0.6, w))
    wants_night = any(n in q.lower() for n in NIGHT)
    wants_alert = any(w in ("suspicious", "threat", "danger", "intruder", "alert", "wrong") for w in words)
    out = []
    for f in frames:
        text = _frame_text(f, zone_label)
        score, why = 0.0, []
        for t, (wgt, src) in terms.items():
            if re.search(rf"\b{re.escape(t)}", text):
                score += wgt
                why.append(t)
        if score and wants_night:
            h = int(f["ts"][11:13])
            score += 0.8 if (h >= 22 or h < 5) else -0.5
        if score and wants_alert and f["frame_id"] in alert_frames:
            score += 1.0
            why.append("raised an alert")
        if score and not f["detections"]:
            score *= 0.4          # an empty frame of the right place ranks below frames with people or vehicles
        if score > 0:
            out.append({"frame": f, "score": round(score, 2), "why": sorted(set(why))[:6]})
    out.sort(key=lambda r: (-r["score"], r["frame"]["ts"]))
    return out


_vec_cache: JsonlCache | None = None


def _embed(texts: list[str]) -> list[list[float]] | None:
    model = env("GEMINI_EMBED_MODEL")
    chain = get_chain()
    gem = next((p for p in chain.providers if p.name == "gemini"), None)
    if not model or not gem:
        return None
    global _vec_cache
    _vec_cache = _vec_cache or JsonlCache("embeddings")
    out: list[list[float] | None] = [_vec_cache.get(JsonlCache.key("emb", model, t)) for t in texts]
    todo = [i for i, v in enumerate(out) if v is None]
    for start in range(0, len(todo), 64):
        batch = [texts[i] for i in todo[start:start + 64]]
        resp = gem.client.embeddings.create(model=model, input=batch)
        for i, d in zip(todo[start:start + 64], resp.data):
            out[i] = d.embedding
            _vec_cache.put(JsonlCache.key("emb", model, texts[i]), d.embedding)
    return out  # type: ignore[return-value]


def _cos(a, b) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)) or 1)


def search(conn, run_id: str, q: str, limit: int = 15) -> dict:
    prop = load_property()
    zl = lambda z: prop.zone_label(z)  # noqa: E731
    frames = index.query_frames(conn, run_id, limit=5000)["frames"]
    alert_frames = {fid for a in index.list_alerts(conn, run_id) for fid in a["evidence_frame_ids"]}
    try:
        vecs = _embed([_frame_text(f, zl) for f in frames] + [q]) if frames else None
    except Exception:  # noqa: BLE001 - fall back to concepts
        vecs = None
    if vecs:
        qv = vecs[-1]
        ranked = sorted(({"frame": f, "score": round(_cos(v, qv), 3), "why": []} for f, v in zip(frames, vecs[:-1])),
                        key=lambda r: -r["score"])
        return {"engine": "embeddings", "results": ranked[:limit]}
    return {"engine": "concepts", "results": _concept_search(frames, q, alert_frames, zl)[:limit]}
