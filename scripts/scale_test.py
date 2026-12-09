"""Scale test: a full 24-hour day per drone (one frame a minute), for 1, 5 and 20 drones.

Measures what the scaling story in the report depends on: frames per second for one worker,
peak memory, database size, index query latency on a full day, and how many LLM calls a day
the hybrid design would make (analyst on new alerts only, perception cached per description).

    python scripts/scale_test.py            # writes web/public/data/scale.json
"""
from __future__ import annotations

import json
import random
import statistics
import sys
import time
import tracemalloc
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent import index  # noqa: E402
from agent.config import load_property  # noqa: E402
from agent.pipeline import AgentSession  # noqa: E402
from agent.schemas import FrameInput, Telemetry  # noqa: E402

PATROL = ["main_gate", "driveway", "garage", "front_door", "backyard", "shed", "perimeter_fence", "parking"]
CARS = [("white", "Toyota", "Innova"), ("blue", "Ford", "F150"), ("red", "Maruti", "Swift"), ("grey", "Hyundai", "Creta"),
        ("black", "Mahindra", "Thar"), ("silver", "Honda", "City")]


def day_frames(seed: int) -> list[FrameInput]:
    """A plausible day: mostly empty frames, commutes, deliveries, visitors, a few night incidents."""
    rnd = random.Random(seed)
    prop = load_property()
    start = datetime.fromisoformat("2026-12-08T00:00:00+05:30")
    events: dict[int, str] = {}

    def put(minute, text):
        events[minute % 1440] = text
    put(8 * 60 + 5, "White Toyota Innova leaving through the main gate")
    put(18 * 60 + 40, "White Toyota Innova entering through the main gate")
    for _ in range(rnd.randint(2, 5)):                       # daytime deliveries
        m = rnd.randint(9 * 60, 19 * 60)
        put(m, "Delivery van at main gate; courier carrying package to front door")
        put(m + 3, "Delivery van leaving through main gate")
    for _ in range(rnd.randint(3, 8)):                       # visitors, some return
        c = rnd.choice(CARS[1:])
        m = rnd.randint(7 * 60, 21 * 60)
        put(m, f"{c[0].capitalize()} {c[1]} {c[2]} entering through the main gate")
        put(m + rnd.randint(10, 40), f"{c[0].capitalize()} {c[1]} {c[2]} leaving through the main gate")
    for _ in range(rnd.randint(0, 2)):                       # night incidents
        m = rnd.choice([rnd.randint(22 * 60, 24 * 60 - 10), rnd.randint(0, 4 * 60)])
        for k in range(rnd.randint(2, 7)):
            put(m + k, "Person in dark hoodie standing near main gate")
    if rnd.random() < 0.3:
        put(rnd.randint(60, 240), "Person climbing the perimeter fence")
    frames = []
    battery = 100.0
    for i in range(1440):
        zone = PATROL[(i // 5) % len(PATROL)]
        battery = 100.0 if i % 90 == 0 else battery - 0.6       # recharges every 90 minutes
        z = prop.zones[zone]
        tel = Telemetry(zone=zone, lat=z["lat"], lon=z["lon"], alt_m=40, battery_pct=round(battery, 1), drone_state="PATROL")
        frames.append(FrameInput(seq=i + 1, ts=(start + timedelta(minutes=i)).isoformat(),
                                 description=events.get(i, f"No activity at {z['label'].lower()}"), telemetry=tel))
    return frames


def run(n_drones: int) -> dict:
    db_path = Path(f"/tmp/vigil-scale-{n_drones}.sqlite")
    conn = index.init_db(db_path, fresh=True)
    tracemalloc.start()
    t0 = time.perf_counter()
    frames_total, alerts_new, escalations, descriptions, windows = 0, 0, 0, set(), 0
    for d in range(n_drones):
        s = AgentSession(f"drone{d:02d}", f"day-{d}", f"Drone {d}", conn=conn)
        for f in day_frames(seed=d):
            out = s.process(f)
            descriptions.add(f.description)
            alerts_new += sum(1 for a in out["alerts"] if a["change"] == "new")
            escalations += sum(1 for a in out["alerts"] if a["change"] == "escalated")
            windows += 1 if out["summary"] else 0
            frames_total += 1
        s.finish()
    elapsed = time.perf_counter() - t0
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    conn.commit()

    def timed(fn, reps=25):
        xs = []
        for _ in range(reps):
            a = time.perf_counter()
            fn()
            xs.append((time.perf_counter() - a) * 1000)
        return round(statistics.median(xs), 2)
    q_object = timed(lambda: index.query_frames(conn, "drone00", object="truck", limit=50))
    q_text = timed(lambda: index.query_frames(conn, "drone00", q="hoodie", limit=50))
    q_time = timed(lambda: index.query_frames(conn, "drone00", from_ts="22:00", to_ts="05:00", limit=50))
    q_ent = timed(lambda: index.list_entities(conn, "drone00"))
    conn.close()
    return {"drones": n_drones, "frames": frames_total, "footage_hours": n_drones * 24,
            "seconds": round(elapsed, 2), "frames_per_second": round(frames_total / elapsed, 1),
            "realtime_factor": round((frames_total * 60) / elapsed),
            "peak_memory_mb": round(peak / 1e6, 1), "db_mb": round(db_path.stat().st_size / 1e6, 2),
            "alerts": alerts_new, "analyst_llm_calls": alerts_new + escalations,
            "perception_llm_calls_cached": len(descriptions), "window_summaries": windows,
            "query_ms": {"by_object": q_object, "full_text": q_text, "by_time": q_time, "visitors": q_ent}}


def main() -> None:
    rows = []
    for n in (1, 5, 20):
        r = run(n)
        rows.append(r)
        print(f"{n:>2} drones: {r['frames']:>6} frames in {r['seconds']:>6}s  {r['frames_per_second']:>7} fps  "
              f"x{r['realtime_factor']} real time  peak {r['peak_memory_mb']} MB  db {r['db_mb']} MB  "
              f"alerts {r['alerts']}  analyst calls {r['analyst_llm_calls']}  query {r['query_ms']}")
    out = {"generated_at": time.strftime("%Y-%m-%d %H:%M"), "frame_interval_s": 60, "rows": rows,
           "machine": "single Python worker, SQLite, no LLM (deterministic perception)"}
    (ROOT / "web" / "public" / "data" / "scale.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
