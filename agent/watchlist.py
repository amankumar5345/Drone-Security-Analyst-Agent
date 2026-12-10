"""The watch list (config/watchlist.yaml): what the open-vocabulary detector looks for, and what the
agent does with each kind of thing it finds."""
from __future__ import annotations

from functools import lru_cache

import yaml

from agent.config import CONFIG_DIR


@lru_cache(maxsize=1)
def load() -> dict:
    return yaml.safe_load((CONFIG_DIR / "watchlist.yaml").read_text())


@lru_cache(maxsize=1)
def items() -> dict[str, dict]:
    """name -> {group, class, alert, conf}"""
    out = {}
    for g, spec in load()["groups"].items():
        for name in spec["items"]:
            out.setdefault(str(name).lower(), {"group": g, "class": spec.get("class", "other"), "alert": spec.get("alert"),
                                               "conf": float(spec.get("conf", 0.3)), "report": spec.get("report", True)})
    return out


def names() -> list[str]:
    """Every name, in model class order."""
    return list(items())


def reported() -> list[str]:
    """Names the agent logs (everything except the absorbing everyday words)."""
    return [n for n, v in items().items() if v["report"]]


def lookup(name: str | None) -> dict | None:
    return items().get((name or "").lower())
