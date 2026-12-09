"""Optional phone alerts through a free Telegram bot.

Set TELEGRAM_BOT_TOKEN (from @BotFather) and TELEGRAM_CHAT_ID on the server. Only live
alerts (frames you inject, videos you upload) of HIGH or CRITICAL severity are sent, at most
one message every 10 seconds. Without the two variables this does nothing.
"""
from __future__ import annotations

import logging
import threading
import time

import httpx

from agent.config import env

log = logging.getLogger("vigil.notify")
_last = 0.0
_lock = threading.Lock()


def enabled() -> bool:
    return bool(env("TELEGRAM_BOT_TOKEN") and env("TELEGRAM_CHAT_ID"))


def _send(text: str) -> None:
    try:
        httpx.post(f"https://api.telegram.org/bot{env('TELEGRAM_BOT_TOKEN')}/sendMessage",
                   json={"chat_id": env("TELEGRAM_CHAT_ID"), "text": text}, timeout=8)
    except Exception as e:  # noqa: BLE001 - notifications must never break the agent
        log.warning("telegram send failed: %s", e)


def alert(a: dict, source: str) -> bool:
    """Send one alert if it qualifies. Returns True if a message was queued."""
    global _last
    if not enabled() or a.get("severity") not in ("HIGH", "CRITICAL") or a.get("change", "new") == "updated":
        return False
    with _lock:
        if time.time() - _last < 10:
            return False
        _last = time.time()
    resp = (a.get("response") or {}).get("text")
    text = f"Vigil {a['severity'].lower()} alert ({source})\n{a['text']}\nNext step: {a.get('recommendation', '')}"
    if resp:
        text += f"\nDrone: {resp}"
    threading.Thread(target=_send, args=(text,), daemon=True).start()
    return True
