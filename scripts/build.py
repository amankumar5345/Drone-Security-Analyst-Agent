"""Offline build: run every scenario, write the seed DB, the static dashboard bundle and metrics.

    python scripts/build.py            # deterministic (no API keys needed)
    python scripts/build.py --llm      # also LLM perception/analyst/summary (uses free tier, cached)

Modes evaluated:
  agent           full design: memory (tracker) + dedupe + rules + template analyst
  baseline        memory-less ablation: every detection is new, every hit is a new alert
  agent_no_fuzzy  agent with typo correction off in the text parser (perception ablation)
  hybrid          agent + LLM perception/analyst (only with --llm and keys)
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from agent import index  # noqa: E402
from agent.config import load_property, load_rules  # noqa: E402
from agent.evaluate import aggregate, score_run  # noqa: E402
from agent.perception import regex  # noqa: E402
from agent.scene import run_video_scenario
from agent.pipeline import load_scenario, run_scenario  # noqa: E402
from agent.providers import get_chain  # noqa: E402
from agent.llm_only import run_llm_only  # noqa: E402

OUT = ROOT / "web" / "public" / "data"
SEED = ROOT / "db" / "seed.sqlite"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", action="store_true", help="use the free LLM providers (results are cached)")
    args = ap.parse_args()
    use_llm = args.llm and get_chain().available
    if args.llm and not use_llm:
        print("! --llm requested but no GEMINI/GROQ keys found; running deterministic build")

    scenarios = [load_scenario(p) for p in sorted((ROOT / "scenarios").glob("*.yaml"))]
    conn = index.init_db(SEED, fresh=True)
    (OUT / "runs").mkdir(parents=True, exist_ok=True)
    prop = load_property()

    modes = ["agent", "baseline", "agent_no_fuzzy"] + (["hybrid", "llm_only"] if use_llm else [])
    per_mode: dict[str, dict] = {m: {} for m in modes}
    latency: dict[str, list] = {m: [] for m in modes}
    calls_before = get_chain().calls
    t0 = time.time()
    scenario_cards = []
    for sc in scenarios:
        if sc.get("split") == "video":
            # real footage has no ground truth: the scene engine builds its own map, areas, logs and alerts
            res = run_video_scenario(sc, conn=conn)
            if res["frames"]:
                res["stats"]["p50_ms"] = 0
            (OUT / "runs" / f"{sc['id']}.json").write_text(json.dumps({**res, "alerts": index.list_alerts(conn, sc["id"]) or res["alerts"],
                                                                        "summaries": index.get_summaries(conn, sc["id"])}, default=str))
            scenario_cards.append(_card(sc, res))
            continue
        gt = sc.get("ground_truth", {})
        for mode in modes:
            if mode == "llm_only":
                if sc.get("split") == "video":
                    continue
                res = run_llm_only(sc)
                per_mode[mode][sc["id"]] = score_run(res, gt)
                latency[mode].append(0)
                continue
            regex_fuzzy = mode != "agent_no_fuzzy"
            _set_fuzzy(regex_fuzzy)
            pipeline_mode = "baseline" if mode == "baseline" else "agent"
            store = mode in ("agent", "hybrid") and (mode == "hybrid" or not use_llm)
            res = run_scenario(sc, conn=conn if store else None, mode=pipeline_mode,
                               use_llm=(mode == "hybrid"), run_id=f"{sc['id']}")
            per_mode[mode][sc["id"]] = score_run(res, gt)
            latency[mode].append(res["stats"]["p50_ms"])
            if store:
                _export_run(sc, res, conn)
                scenario_cards.append(_card(sc, res))
        _set_fuzzy(True)

    metrics = {"generated_at": time.strftime("%Y-%m-%d %H:%M"), "modes": {}, "per_scenario": {},
               "llm_enabled": use_llm, "llm_calls": get_chain().calls - calls_before,
               "build_seconds": round(time.time() - t0, 2)}
    splits = {sc["id"]: sc.get("split", "dev") for sc in scenarios}
    metrics["splits"] = splits
    for m in modes:
        agg = aggregate({k: v for k, v in per_mode[m].items() if splits[k] != "video"}) if per_mode[m] else None
        if agg is None:
            continue
        agg["dev"] = aggregate({k: v for k, v in per_mode[m].items() if splits[k] == "dev"})
        held = {k: v for k, v in per_mode[m].items() if splits[k] == "heldout"}
        agg["heldout"] = aggregate(held) if held else None
        agg["p50_ms_per_frame"] = round(sorted(latency[m])[len(latency[m]) // 2], 3)
        metrics["modes"][m] = agg
    for sid in per_mode["agent"]:
        metrics["per_scenario"][sid] = {m: {k: v for k, v in per_mode[m][sid].items() if k != "latencies"}
                                        for m in modes if sid in per_mode[m]}
    if not use_llm:
        for m in ("hybrid", "llm_only"):
            metrics["modes"][m] = {"pending": True, "note": "Run `python scripts/build.py --llm` with free Gemini/Groq keys."}
    hist = ROOT / "config" / "eval_history.json"
    metrics["history"] = json.loads(hist.read_text()) if hist.exists() else []

    rules = load_rules()["rules"]
    (OUT / "index.json").write_text(json.dumps({
        "property": prop.raw, "scenarios": scenario_cards,
        "rules": [{k: r.get(k) for k in ("id", "category", "severity", "text", "window", "zones", "dwell_min")} for r in rules],
        "generated_at": metrics["generated_at"], "llm_enabled": use_llm,
        # optional results from scripts/visdrone.py (needs the 1.5 GB VisDrone-VID download)
        "has_visdrone_eval": (OUT / "visdrone_eval.json").exists()}, indent=1, default=str))
    (OUT / "metrics.json").write_text(json.dumps(metrics, indent=1, default=str))
    conn.commit()
    conn.execute("VACUUM")
    conn.close()
    print(f"built {len(scenarios)} scenarios × {len(modes)} modes in {metrics['build_seconds']}s, "
          f"LLM calls: {metrics['llm_calls']}")
    for m, agg in metrics["modes"].items():
        if not agg.get("pending"):
            for split in ("dev", "heldout"):
                a = agg.get(split)
                if a:
                    print(f"  {m:15s} {split:8s} P={a['precision']:.2f} R={a['recall']:.2f} F1={a['f1']:.2f} "
                          f"FP/h={a['false_alerts_per_hour']} visits={a['visit_accuracy']}")


def _set_fuzzy(on: bool) -> None:
    regex.FUZZY = on


def _card(sc: dict, res: dict) -> dict:
    sev = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]
    top = max((a["severity"] for a in res["alerts"]), key=sev.index, default=None)
    return {"id": sc["id"], "title": sc.get("title"), "blurb": sc.get("blurb"), "start": res["stats"]["start"],
            "end": res["stats"]["end"], "frames": res["stats"]["frames"], "alerts": len(res["alerts"]),
            "entities": res["stats"]["entities"], "top_severity": top, "split": sc.get("split", "dev"), "one_sentence": res["one_sentence"],
            "thumb": next((f.get("image") for f in sc.get("frames", []) if f.get("image")), None)}


def _export_run(sc: dict, res: dict, conn) -> None:
    rid = res["run_id"]
    data = {"run_id": rid, "scenario": {k: sc.get(k) for k in ("id", "title", "blurb", "start")},
            "frames": [f["frame"] for f in res["frames"]], "events": res["events"],
            "alerts": [a for a in index.list_alerts(conn, rid)], "entities": res["entities"],
            "summaries": index.get_summaries(conn, rid), "one_sentence": res["one_sentence"],
            "paragraph": res["paragraph"], "stats": res["stats"]}
    (OUT / "runs" / f"{rid}.json").write_text(json.dumps(data, default=str))


if __name__ == "__main__":
    main()
