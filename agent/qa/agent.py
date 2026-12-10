"""Q&A agent: LLM with tool calling over the frame index, with citation validation.

Order: answer cache -> provider chain (max 4 tool rounds) -> deterministic fallback.
The LLM must call tools; it never answers from memory. Cited frame IDs are checked
against the index and invalid ones are dropped.
"""
from __future__ import annotations

import json
import logging
import re

from agent import index
from agent.config import CONFIG_DIR
from agent.providers import AllProvidersFailed, get_chain
from agent.qa import fallback
from agent.qa.tools import TOOL_SPECS, call_tool

log = logging.getLogger("vigil.qa")
_answer_cache: dict[tuple[str, str], dict] = {}


def ask(conn, run_id: str, question: str, use_llm: bool = True) -> dict:
    question = question.strip()[:300]
    key = (run_id, question.lower())
    if key in _answer_cache:
        return {**_answer_cache[key], "cached": True}
    chain = get_chain()
    result = None
    if use_llm and chain.available:
        try:
            result = _llm_answer(conn, run_id, question, chain)
        except (AllProvidersFailed, ValueError, KeyError) as e:
            log.warning("LLM Q&A failed, using fallback: %s", e)
    if result is None:
        result = {**fallback.answer(conn, run_id, question), "answered_by": "fallback"}
    valid = index.frame_ids_exist(conn, run_id, result.get("citations", []))
    result["citations"] = [c for c in dict.fromkeys(result.get("citations", [])) if c in valid]
    _answer_cache[key] = result
    return result


def _llm_answer(conn, run_id: str, question: str, chain) -> dict:
    system = (CONFIG_DIR / "prompts" / "qa_system.md").read_text()
    messages: list[dict] = [{"role": "system", "content": system}, {"role": "user", "content": question}]
    used_tools: list[str] = []
    guide_used: list[dict] = []
    provider = None
    for _ in range(4):
        resp, provider = chain.chat(messages, tools=TOOL_SPECS, temperature=0.1)
        msg = resp.choices[0].message
        if msg.tool_calls:
            messages.append({"role": "assistant", "content": msg.content or "",
                             "tool_calls": [{"id": tc.id, "type": "function",
                                             "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                                            for tc in msg.tool_calls]})
            for tc in msg.tool_calls:
                args = json.loads(tc.function.arguments or "{}")
                out = call_tool(conn, run_id, tc.function.name, args)
                used_tools.append(tc.function.name)
                if tc.function.name == "search_guide":
                    guide_used += [x for x in out["sections"][:2] if x not in guide_used]
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps(out, default=str)[:6000]})
            continue
        text = msg.content or ""
        if not used_tools:
            raise ValueError("model answered without using tools")
        cites = re.findall(r"[\w.]+/F\d{4}", text)
        text = re.sub(r"\s*\[?\(?[\w.]+/F\d{4}\)?\]?", "", text).strip()
        return {"answer": text, "citations": cites, "tools": used_tools, "answered_by": provider, "guide": guide_used[:3]}
    raise ValueError("too many tool rounds")
