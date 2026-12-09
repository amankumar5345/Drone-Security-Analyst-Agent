"""Check that each free LLM provider in .env answers. python scripts/check_providers.py"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")
from agent.providers import ProviderChain, get_chain  # noqa: E402

chain = get_chain()
if not chain.available:
    print("No providers configured. Fill GEMINI_* and/or GROQ_* in .env (see .env.example).")
    sys.exit(1)
for p in chain.providers:
    t0 = time.time()
    try:
        data, _ = ProviderChain([p]).complete_json("Reply with JSON only.", 'Return {"ok": true}')
        print(f"{p.name:7s} OK   {int((time.time() - t0) * 1000)}ms  model={p.model}  -> {data}")
    except Exception as e:  # noqa: BLE001
        print(f"{p.name:7s} FAIL {e}")
