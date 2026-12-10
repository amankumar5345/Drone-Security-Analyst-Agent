# Vigil: drone security analyst agent

A prototype for the FlytBase Agentic AI assignment. A docked drone watches one property;
Vigil turns its frames and telemetry into **memory** (who came, how often, for how long)
and **judgement** (alerts with evidence, a reason and one recommended action).
Everything runs on free tiers.

## What is in the box

| Requirement in the brief | Where |
|---|---|
| Process simulated telemetry and video frames | `scenarios/*.yaml`, `agent/pipeline.py` |
| Identify objects and events, log with context | `agent/perception/`, `agent/tracker.py` → *"Blue Ford F150 spotted at garage, 12:00."* |
| Security and safety alerts from your own rules | `config/rules.yaml`, `agent/rules.py`, `agent/alerts.py` → *"Person loitering at main gate since 23:58, 00:01."* |
| Frame-by-frame index, query by time or object | `db/schema.sql` (SQLite + FTS5), `agent/index.py`, `GET /api/runs/{id}/frames?object=truck` |
| Tests | `tests/` (39 tests: "truck logged correctly", "alert raised at midnight", …) |
| AI-generated component | the rules engine; see `PROMPTS.md` |
| Dashboard (brownie point) | `web/`: landing page with a live 3D scene, console with plan, replay, alerts, visitors, index, Q&A, evaluation |
| One-sentence video summary | every run, `agent/memory.py` (LLM rewrite optional) |
| Follow-up questions | `POST /api/ask`, tool-calling agent with frame citations and a deterministic fallback |

## Run it locally (5 minutes)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-api.txt
cp .env.example .env            # optional: add free Gemini / Groq keys
python scripts/build.py         # runs all scenarios, writes db/seed.sqlite + web/public/data + metrics
python -m pytest -q             # 39 tests
cd web && npm ci && npm run build && cd ..
uvicorn api.main:app --port 8000   # open http://localhost:8000
```
For frontend development, run `npm run dev` in `web/` (it proxies `/api` to port 8000).

With keys in `.env`: `python scripts/check_providers.py`, then `python scripts/build.py --llm`
adds LLM perception, LLM-written explanations and the hybrid evaluation mode. Outputs are
cached in `cache/*.jsonl`, so re-running costs no API calls.

## Real drone footage: VisDrone
[VisDrone](https://github.com/VisDrone/VisDrone-Dataset) gives real aerial video with every object boxed and
tracked by ID. Download **VisDrone2019-VID-val** (1.49 GB, Google Drive or Baidu link on that page), unzip into
`data/`, then on a laptop:
```bash
python scripts/visdrone.py track-eval  --root data/VisDrone2019-VID-val   # memory: identity F1, switches; position vs attributes
pip install ultralytics
python scripts/visdrone.py detect-eval --root data/VisDrone2019-VID-val   # YOLOv8n precision/recall by object size
python scripts/visdrone.py convert     --root data/VisDrone2019-VID-val --seq <name> --zone parking --start 14:00
python scripts/build.py
git add web/public/data scenarios && git commit -m "VisDrone results" && git push
```
- `track-eval` feeds the ground-truth boxes to the tracker, so it measures memory alone.
- `detect-eval` shows how an off-the-shelf detector copes with small objects seen from above.
- `convert` turns a sequence into a replayable run (frames, boxes, estimated vehicle colours), so
  "show all truck events" works on real footage. Use a night `--start` on a quiet sequence to see
  after-hours rules; on a busy road it would flag every car.
- The dataset page states no licence; frames are research data. Check its terms before publishing
  thumbnails, and credit VisDrone (Zhu et al., AISKYEYE).

## Drone-trained detector (VisDrone fine-tune)
Standard detectors miss most objects seen from a drone. `scripts/train_visdrone.py` fine-tunes YOLOv8n on
VisDrone-DET (mirrored by Ultralytics on GitHub), evaluates it against the standard model on the same
validation images, and exports it to ONNX. The upload page runs it in the browser with ONNX Runtime Web.
```bash
python scripts/train_visdrone.py prepare --zips data/zips --out data/VisDrone-yolo [--train-limit 2000]
python scripts/train_visdrone.py eval  --model yolov8n.pt --classes coco --data data/VisDrone-yolo
python scripts/train_visdrone.py train --data data/VisDrone-yolo --epochs 10 --device cpu      # or --device 0 on a GPU
python scripts/train_visdrone.py eval  --model runs/vigil-visdrone/weights/best.pt --classes visdrone --data data/VisDrone-yolo
python scripts/train_visdrone.py export --model runs/vigil-visdrone/weights/best.pt
```
For a stronger model, run `notebooks/train_visdrone_gpu.ipynb` on a free Kaggle or Colab GPU (full data,
50 epochs) and commit the three files it produces. Results appear on the Evaluation page.

## Upload any video (in the deployed app)
Console → Real video → drop a clip, choose the zone the camera watches and the clock time.
- **In the browser:** frames are sampled (one every 1–10 s, up to 60), COCO-SSD detects people,
  vehicles and animals (TensorFlow.js, model hosted in `web/public/models/coco-ssd`, Apache-2.0),
  vehicle colour is estimated from the pixels and motion from box displacement. The video never
  leaves the device; only small JPEG frames and detections are sent.
- **On the server (`agent/video.py`):** with a Gemini key, up to 10 key frames are captioned
  (paced for the free rate limit) and fused with the detections; then the normal tracker, rules,
  alerts and index run. The upload becomes a run you can replay, search and ask about.
  Uploads are kept for two hours on the free instance.

## Real video (offline, on your laptop)
```bash
pip install -r requirements-offline.txt          # OpenCV, Ultralytics YOLO, transformers, Ollama client
ollama pull moondream                             # or set --vlm gemini
python scripts/video_ingest.py --video data/video/clip.mp4 --zone driveway --vlm ollama --clip \
       --source-credit "Clip: <author>, <licence>"
python scripts/build.py
```
YOLO decides what is there; the caption adds colour, make and action; both become the same
`Detection` schema as text frames. CLIP labels are recorded for the perception comparison.

## Deploy free on Render
1. Push this folder to a GitHub repository (commit `db/seed.sqlite`, `cache/` and `web/public/data`).
2. Render → New → Blueprint → pick the repo. `render.yaml` creates one free Docker web service that
   serves both the dashboard and the API.
3. Optionally add `GEMINI_API_KEY`, `GEMINI_MODEL`, `GROQ_API_KEY`, `GROQ_MODEL` in the Render dashboard.
4. Free services sleep after 15 idle minutes; the dashboard shows "Agent waking up" and keeps working
   from the saved runs. A cron-job.org ping to `/health` every 10 minutes keeps it awake during review.

## Results (deterministic build, no API keys)

| Mode | Set | Precision | Recall | F1 | False alerts / hour |
|---|---|---|---|---|---|
| Vigil (memory + rules) | development (7) | 1.00 | 1.00 | 1.00 | 0.00 |
| Vigil | **held-out (2)** | 0.75 | 1.00 | **0.86** | 0.15 |
| Same rules, no memory | development | 0.42 | 0.79 | 0.55 | 0.88 |
| Vigil without typo repair | development | 1.00 | 0.93 | 0.96 | 0.00 |

The development scenarios were written alongside the rules, so read 1.00 as a regression check.
The held-out scenarios were written afterwards and exposed a real weakness: a courier waiting at
the gate at 22:51 is flagged as loitering, because the rules cannot see that a delivery van is
parked there.

## What else is in it
- **Three-way experiment:** `python scripts/build.py --llm` scores rules-with-memory, the hybrid
  (LLM perception and explanations) and an LLM-only agent (`agent/llm_only.py`) on the same ground truth.
- **Iteration log:** the first held-out set exposed a courier false alarm; a context rule (courier *and*
  delivery van on site) fixed it, and a second held-out set checks both sides. See Evaluation → "How the agent improved".
- **Scale test:** `python scripts/scale_test.py` runs a full day for 1, 5 and 20 drones. It found a missing
  index (object search 58 ms → 0.6 ms at 20 drones); one worker handles about 1,400 frames per second.
- **Drone responses:** every alert issues a structured, simulated command (hold, track, capture, return
  to dock) shown on the map (`agent/response.py`).
- **Meaning search:** Frame index → "Describe it". Uses Gemini embeddings when `GEMINI_EMBED_MODEL` is set,
  otherwise a security vocabulary (`agent/semantic.py`).
- **Incident report:** Console → Incident report, printable or saved as PDF from the browser.
- **Saved footage:** Real video → "Save as a demo run", then `python scripts/import_upload.py <file>`.
- **Phone alerts (optional):** set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.
- **Real footage, saved:** Real video → Saved footage holds a VisDrone validation sequence (never used in
  training) seen by the fine-tuned detector: `python scripts/train_visdrone.py demo --images <VisDrone-DET val images>
  --seq 0000291 --model runs/vigil-visdrone/weights/best.pt`. The drone moves between frames, so each frame
  records the camera motion (ORB features + RANSAC) and the tracker shifts remembered boxes before matching
  (camera-motion compensation, as in BoT-SORT); after a view cut it never re-identifies by colour alone.
  Vehicle colour uses grey-world white balance and a chroma test, so dusk tint and sky-lit shade don't turn
  grey cars blue.
- **Guided tour:** "Take the tour" on the start page or in the console bar walks through nine views.
- **Live on the server:** Replay → "Live on the server" streams a run through a fresh agent over
  server-sent events (`GET /api/stream/{scenario}`), one frame at a time, and the map, log and alerts update
  as each result arrives. Finished live runs open in every console view for 30 minutes.
- **Owner feedback:** on any alert, say whether it was right. "I know this vehicle" registers it; "False
  alarm here" silences that rule for that kind of object in that zone. Feedback applies to new live runs,
  streams and uploads (never to saved runs or the evaluation), the log says when it held an alert back, and
  Settings lists everything learned, with undo (`agent/feedback.py`).
- **Unusual for the hour:** `scripts/learn_routine.py` simulates four weeks of patrols from the household
  routine in `config/routine.yaml` and learns, per zone, hour and object type, on how many days each was seen.
  Sightings seen on under 10% of days become insights ("a person at the main gate was seen around this hour on
  only 1 of the last 28 days"). They are context, kept apart from alerts, so the metrics are unchanged; the
  normal day produces none. Ask "anything unusual?" to list them.
- **CI and keep-alive:** `.github/workflows/ci.yml` rebuilds, tests and fails on an evaluation regression;
  `keepalive.yml` pings the free server every 10 minutes.

## Design decisions
- **Rules decide, the analyst explains.** Alerts are deterministic and testable; the LLM (or a
  fact template) adds the reason and one action, may raise severity one level, never lower it.
- **Entity vs visit.** "Blue F150 entered twice" = one entity, two visits. Vehicles leave by exiting
  or re-entering, not by being out of view. People are matched only within one session and only by
  clothing; no faces, no number plates.
- **Precompute heavy, serve light.** Model calls run offline and are cached; the server replays,
  injects and answers. Every LLM step has a deterministic fallback, labelled in the UI.
- **Scaling.** One queue per drone, stateless workers keyed by property, tracker state in Redis,
  Postgres + pgvector instead of SQLite, analyst called only on new alerts.

## Layout
```
agent/        schemas, perception (regex + LLM), telemetry, tracker, rules, alerts, analyst,
              memory (summaries), index (SQLite), evaluate, qa (tools, agent, fallback), pipeline
api/          FastAPI: read API, sandbox (live injection), Q&A, serves the built dashboard
config/       property.yaml, rules.yaml, prompts/
scenarios/    9 scenarios with ground truth (2 held-out)
scripts/      build.py, video_ingest.py, check_providers.py
web/          React + Vite + Framer Motion + three.js dashboard
```
