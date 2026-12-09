# AI tool log

Keep one entry per significant prompt. The report's "AI tool usage" section and the
20% process part of the video are built from this file.

| # | Tool | What I asked | What came back | What I changed, and why |
|---|------|--------------|----------------|-------------------------|
| 1 | Claude | Analyse the FlytBase brief; propose one product, features, stack, architecture | Blueprint: Vigil, "rules decide, the LLM explains", memory-first | Chose free-tier only; precompute heavy work offline |
| 2 | Claude | Generate the rules engine from config/rules.yaml (the AI-generated component) | rules.py + rules.yaml | YAML parsed `on:` as a boolean, renamed to `trigger:`; added exclude_actions so a person running away is not "loitering"; zone-based dedupe for people |
| 3 | Claude | Tracker: entity vs visit, re-identification | tracker.py | Parked car out of view was counted as leaving: vehicles now leave only by exiting or re-entering; "leaving the shed" became a move, not an exit |
| 4 | Claude | Held-out scenarios written before looking at outputs | 08, 09 | Left the courier false alarm unfixed on purpose to keep the held-out score honest |
| … | | | | |
