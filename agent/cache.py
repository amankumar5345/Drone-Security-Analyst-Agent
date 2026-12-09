"""Append-only JSONL cache for LLM/VLM outputs.

Keyed by sha256(namespace + model + prompt version + input). It is committed to git, so a
rebuild makes zero API calls unless a prompt or input changes.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from agent.config import ROOT

CACHE_DIR = ROOT / "cache"


class JsonlCache:
    def __init__(self, namespace: str):
        self.path = CACHE_DIR / f"{namespace}.jsonl"
        self._mem: dict[str, dict] = {}
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                if line.strip():
                    row = json.loads(line)
                    self._mem[row["key"]] = row["value"]

    @staticmethod
    def key(*parts: str) -> str:
        return hashlib.sha256("␟".join(parts).encode()).hexdigest()[:24]

    def get(self, key: str):
        return self._mem.get(key)

    def put(self, key: str, value) -> None:
        self._mem[key] = value
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as f:
            f.write(json.dumps({"key": key, "value": value}) + "\n")
