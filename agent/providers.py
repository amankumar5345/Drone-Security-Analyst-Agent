"""Free-tier LLM provider chain.

Gemini and Groq both expose OpenAI-compatible endpoints, so one client class covers
both. The chain tries each provider in order and falls through on 429s, timeouts and
invalid JSON. When every provider fails, callers use their deterministic fallback.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field

from agent.config import env

log = logging.getLogger("vigil.providers")


class AllProvidersFailed(RuntimeError):
    pass


@dataclass
class Provider:
    name: str
    base_url: str
    api_key: str
    model: str
    timeout: float = 12.0
    last_status: str = "unused"
    last_latency_ms: int | None = None
    extra_body: dict | None = None        # provider-specific request fields (e.g. OpenRouter's reasoning switch)
    headers: dict | None = None
    _client: object = field(default=None, repr=False)

    @property
    def client(self):
        if self._client is None:
            from openai import OpenAI
            self._client = OpenAI(base_url=self.base_url, api_key=self.api_key, timeout=self.timeout, max_retries=0,
                                  default_headers=self.headers or None)
        return self._client

    def chat(self, messages: list[dict], *, json_mode: bool = False, tools: list | None = None,
             temperature: float = 0.2):
        kwargs: dict = {"model": self.model, "messages": messages, "temperature": temperature}
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        if tools:
            kwargs["tools"] = tools
        if self.extra_body:
            kwargs["extra_body"] = self.extra_body
        t0 = time.time()
        try:
            resp = self.client.chat.completions.create(**kwargs)
            self.last_status = "ok"
            return resp
        except Exception as e:  # noqa: BLE001 - every failure means "try the next provider"
            code = getattr(e, "status_code", None)
            self.last_status = f"error {code or type(e).__name__}"
            raise
        finally:
            self.last_latency_ms = int((time.time() - t0) * 1000)


class ProviderChain:
    def __init__(self, providers: list[Provider]):
        self.providers = providers
        self.calls = 0

    @property
    def available(self) -> bool:
        return bool(self.providers)

    def status(self) -> list[dict]:
        return [{"name": p.name, "model": p.model, "status": p.last_status, "latency_ms": p.last_latency_ms}
                for p in self.providers]

    def chat(self, messages: list[dict], **kw):
        errors = []
        for p in self.providers:
            try:
                self.calls += 1
                return p.chat(messages, **kw), p.name
            except Exception as e:  # noqa: BLE001
                errors.append(f"{p.name}: {e}")
                log.warning("provider %s failed: %s", p.name, e)
        raise AllProvidersFailed("; ".join(errors) or "no providers configured")

    def complete_json(self, system: str, user: str) -> tuple[dict, str]:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        errors = []
        for p in self.providers:
            for attempt in range(2):
                try:
                    self.calls += 1
                    resp = p.chat(messages, json_mode=True)
                    text = resp.choices[0].message.content or ""
                    return _loads(text), p.name
                except json.JSONDecodeError as e:
                    messages = messages + [{"role": "user", "content": f"That was not valid JSON ({e}). Reply with JSON only."}]
                    errors.append(f"{p.name}: bad json")
                    continue
                except Exception as e:  # noqa: BLE001
                    errors.append(f"{p.name}: {e}")
                    break
        raise AllProvidersFailed("; ".join(errors))


def _loads(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    return json.loads(text)


_chain: ProviderChain | None = None


def get_chain() -> ProviderChain:
    """Build the chain from environment variables. Missing keys simply drop a provider."""
    global _chain
    if _chain is None:
        providers = []
        if env("GEMINI_API_KEY") and env("GEMINI_MODEL"):
            providers.append(Provider("gemini", env("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"),
                                      env("GEMINI_API_KEY"), env("GEMINI_MODEL")))
        if env("GROQ_API_KEY") and env("GROQ_MODEL"):
            providers.append(Provider("groq", env("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
                                      env("GROQ_API_KEY"), env("GROQ_MODEL")))
        _chain = ProviderChain(providers)
    return _chain


def reset_chain(chain: ProviderChain | None = None) -> None:
    global _chain
    _chain = chain
