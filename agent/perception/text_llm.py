"""LLM text perception with cache and regex fallback."""
from __future__ import annotations

import logging

from agent.cache import JsonlCache
from agent.config import CONFIG_DIR
from agent.perception import regex
from agent.providers import AllProvidersFailed, get_chain
from agent.schemas import Detection

log = logging.getLogger("vigil.perception")
PROMPT_VERSION = "p1"
_cache = None


def _get_cache() -> JsonlCache:
    global _cache
    if _cache is None:
        _cache = JsonlCache("perception")
    return _cache


def perceive(description: str | None, default_zone: str | None = None, use_llm: bool = True) -> tuple[list[Detection], str]:
    """Returns (detections, source) where source is 'llm', 'llm-cache' or 'regex'."""
    if not description:
        return [], "none"
    chain = get_chain()
    cache = _get_cache()
    key = JsonlCache.key("perception", PROMPT_VERSION, description)
    cached = cache.get(key)
    if use_llm and cached is not None:
        return _to_dets(cached, default_zone, "llm"), "llm-cache"
    if use_llm and chain.available:
        system = (CONFIG_DIR / "prompts" / "perception.md").read_text()
        try:
            data, _provider = chain.complete_json(system, description)
            cache.put(key, data)
            return _to_dets(data, default_zone, "llm"), "llm"
        except (AllProvidersFailed, ValueError) as e:
            log.warning("LLM perception failed, using regex: %s", e)
    return regex.perceive(description, default_zone), "regex"


def _to_dets(data: dict, default_zone: str | None, source: str) -> list[Detection]:
    out = []
    for d in data.get("detections", []):
        try:
            det = Detection(**{k: v for k, v in d.items() if v is not None})
        except Exception:  # noqa: BLE001 - skip malformed entries rather than failing the frame
            continue
        det.zone = det.zone or default_zone
        det.source = source
        out.append(det)
    return out
