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
| Tests | `tests/` (65 tests: "truck logged correctly", "alert raised at midnight", live stream, feedback, …) |
| AI-generated component | the rules engine; see `PROMPTS.md` |
| Dashboard (brownie point) | `web/`: landing page with a live 3D scene, console with plan, replay, alerts, visitors, index, Q&A, evaluation |
| One-sentence video summary | every run, `agent/memory.py` (LLM rewrite optional) |
| Follow-up questions | `POST /api/ask`, tool-calling agent with frame citations and a deterministic fallback |

## How it works

Live demo: <https://vigil-drone-security.onrender.com> (the free server takes about a minute to wake).
The same explanation, with a clickable diagram, is at [/how](https://vigil-drone-security.onrender.com/how).

One agent pipeline runs in three places: **offline**, to build the saved runs and score them; **on the
server**, for live streams, typed-in frames and uploaded video; and **behind every answer** in Ask.
Rules decide alerts, memory supplies the facts, and language models only describe and explain.

### Architecture

```mermaid
flowchart LR
  subgraph IN["Inputs"]
    SIM["Simulated patrols<br/>text frames + telemetry<br/>scenarios/*.yaml"]
    VID["Your video<br/>YOLOv8n (VisDrone) in the browser"]
    LIVE["Live on the server<br/>SSE stream or typed frames"]
  end

  subgraph AGENT["Agent: one AgentSession per run (agent/)"]
    direction TB
    P["Perception<br/>text or boxes to detections"] --> T["Telemetry monitor<br/>battery, gaps, geofence, altitude"]
    T --> M["Memory<br/>entities, visits, dwell<br/>camera-motion compensation"]
    M --> R["Rules<br/>12 YAML rules + context"]
    R --> A["Alert manager<br/>dedupe, escalate, resolve"]
    A --> AN["Analyst<br/>reason + one action"]
    AN --> D["Drone response<br/>hold, track, capture, return"]
  end

  subgraph CTX["Context"]
    LLM["Free LLMs<br/>Gemini, then Groq, cached"]
    RT["Learned routine<br/>rare for this hour?"]
    FB["Owner feedback<br/>registered, false alarm"]
  end

  DB[("Index: SQLite + FTS5<br/>frames, detections, entities,<br/>visits, events, alerts,<br/>summaries, feedback")]

  subgraph OUT["Out"]
    API["FastAPI<br/>REST, SSE stream, Q&A agent"]
    UI["Console<br/>React + Vite"]
    TG["Telegram alerts<br/>optional"]
  end

  subgraph OFF["Offline: laptop or CI"]
    B["build.py<br/>run + score scenarios"]
    TR["train_visdrone.py<br/>fine-tune, export ONNX"]
    LR["learn_routine.py<br/>4 weeks of patrols"]
    CI["GitHub Actions<br/>tests + eval gate"]
  end

  SIM --> P
  VID --> P
  LIVE --> P
  LLM -.-> P
  LLM -.-> AN
  RT -.-> M
  FB -.-> R
  AGENT -- "writes every frame" --> DB
  DB --> API
  API --> UI
  API --> TG
  B -- "seed DB, run files, metrics" --> DB
  TR -. "model.onnx" .-> VID
  LR -. "routine baseline" .-> RT
  CI -. "deploy" .-> API
```

| Part | What it does | Where |
|---|---|---|
| Perception | Text frames go to an LLM with a strict JSON schema (cached) or to a typo-tolerant parser; video boxes are mapped from detector classes, colour read from pixels after white balance. | `agent/perception/`, `agent/video.py` |
| Telemetry monitor | Missing telemetry, low battery, leaving the geofence, wrong altitude become safety events. | `agent/telemetry.py` |
| Memory | Matches detections to entities: by position for video (after shifting remembered boxes by the drone's own motion), by make/model/colour for text, by clothing for people within one session. Opens and closes visits, times dwell. | `agent/tracker.py` |
| Rules | 12 readable rules decide every alert; context (courier + delivery van) and owner feedback can hold one back, with the reason recorded. | `config/rules.yaml`, `agent/rules.py` |
| Alert manager | One alert per subject and rule; repeats update it, persistent ones escalate, minor ones resolve on exit. | `agent/alerts.py` |
| Analyst | Reason and one action per new or escalated alert, by LLM or fact template; may raise severity, never lower it. | `agent/analyst.py` |
| Drone response | A structured, simulated command for every alert. | `agent/response.py` |
| Learned routine | "Unusual for the hour" insights from four weeks of simulated patrols; context, not alerts. | `agent/routine.py` |
| Owner feedback | Registered vehicles and flagged false alarms, applied to new live sessions. | `agent/feedback.py` |
| Index | Everything is written as it happens; full-text search over frames. | `db/schema.sql`, `agent/index.py` |
| Q&A | Tool-calling agent over the index, with frame citations and a rule-based fallback. | `agent/qa/` |

### The life of one frame

The same ten steps run for every frame, whether it comes from a scenario, a video or a live stream
(about 0.3 ms per frame without language models).

```mermaid
sequenceDiagram
  autonumber
  participant S as Source
  participant P as Perception
  participant T as Telemetry
  participant M as Memory
  participant RT as Routine
  participant R as Rules
  participant A as Alerts + Analyst
  participant DB as Index
  S->>P: frame (text or boxes) + telemetry + camera motion
  P->>T: typed detections
  T->>T: battery, signal, geofence, altitude
  T->>M: detections
  M->>M: shift boxes by drone motion, match entities, open/close visits
  M->>RT: arrivals and moves
  RT-->>DB: "unusual for the hour" insight (no alert)
  M->>R: observations with dwell, visit count, registered?
  R->>R: context and owner feedback may hold a rule back
  R->>A: rule hits
  A->>A: dedupe or escalate, reason, one action, drone command
  A->>DB: frame, detections, events, alerts
  DB->>DB: every 10 frames, a short note; run summary from the notes
```

1. **Frame arrives:** a text description or detector boxes, with zone, altitude, battery and state.
2. **Perception:** the frame becomes typed detections.
3. **Telemetry check:** a drone in trouble is flagged even on an empty frame.
4. **Memory:** each detection is matched to an entity; arrivals, returns, moves and departures are logged.
5. **Routine check:** arrivals that are rare for this zone and hour become insights.
6. **Rules:** observations are tested against the twelve rules.
7. **Alert manager:** a hit opens or updates one alert per subject.
8. **Analyst and response:** reason, one action, a drone command, optionally a phone alert.
9. **Index and notes:** everything is written at once; rolling notes keep summary cost flat.
10. **Answers:** Ask searches only this index and cites frames.

### Four ways in

| Path | Steps |
|---|---|
| Saved runs | scenario YAML → `build.py` runs the agent → seed DB, run files, metrics → console replays them instantly |
| Your video | draw areas on the first frame → browser detects (YOLOv8n, VisDrone) and measures drone motion, one frame a second → `POST /api/video/jobs` → scene engine builds a mosaic map, tracks, video-specific logs and alerts → Replay plays your clip with the boxes (run kept two hours) |
| Live on the server | Replay → "Live on the server" → `GET /api/stream/{scenario}` → one frame per tick → server-sent event → map, log and alerts update |
| Questions | Ask → Gemini or Groq picks tools (`search_frames`, `list_alerts`, `search_entities`, `list_unusual`, …) → answer cites frames; no key → rule-based router |

### Stack, all free

| Layer | Choice | Why |
|---|---|---|
| Agent | Python 3.11, Pydantic, YAML rules | Readable, testable, no framework lock-in |
| Language models | Gemini and Groq free tiers, OpenAI-compatible client | Fallback chain and a response cache; works with no key |
| Vision | YOLOv8n fine-tuned on VisDrone, ONNX Runtime Web; COCO-SSD | Runs in the visitor's browser, so the server needs no GPU |
| Storage | SQLite + FTS5 | One file, full-text search, sub-millisecond queries at this scale |
| API | FastAPI, server-sent events, slowapi | Streaming without websockets; rate limits for a shared demo |
| Dashboard | React, Vite, Framer Motion, three.js | Saved runs are static files, so it works while the server wakes |
| Hosting | Render free tier (Docker), GitHub Actions | Tests and an evaluation gate on every push |

## Run it locally (5 minutes)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-api.txt
cp .env.example .env            # optional: add free Gemini / Groq keys
python scripts/build.py         # runs all scenarios, writes db/seed.sqlite + web/public/data + metrics
python -m pytest -q             # 65 tests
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
548 validation images, and exports it to ONNX. The upload page runs it in the browser with ONNX Runtime Web.
```bash
python scripts/train_visdrone.py prepare --zips data/zips --out data/VisDrone-yolo [--train-limit 2000]
python scripts/train_visdrone.py eval  --model yolov8n.pt --classes coco --data data/VisDrone-yolo
python scripts/train_visdrone.py train --data data/VisDrone-yolo --epochs 10 --device cpu      # or --device 0 on a GPU
python scripts/train_visdrone.py sweep --model runs/vigil-visdrone/weights/best.pt --data data/VisDrone-yolo \
       --configs 640,960,640+2x2,960+2x2,640+3x3          # input size and tiling, best threshold for each
python scripts/train_visdrone.py export --model runs/vigil-visdrone/weights/best.pt --imgsz 960 --from-sweep sweep
```

**Seeing small objects.** The same model scores very differently depending on how it looks at a frame
(548 validation images, IoU 0.5, people and vehicles, each with its best threshold, time per image on a 2-core CPU):

| Setting | Time | Precision | Recall | Small objects found | People found | F1 |
|---|---|---|---|---|---|---|
| 640 px | 79 ms | 63% | 44% | 30% | 29% | 52% |
| 960 px (app: **Fast**) | 139 ms | 72% | 50% | 38% | 36% | 59% |
| 640 px + 2×2 tiles | 356 ms | 71% | 52% | 39% | 38% | 60% |
| 960 px + 2×2 tiles (app: **Thorough**) | 694 ms | 69% | 58% | 48% | 45% | **63%** |
| 640 px + 3×3 tiles | 709 ms | 66% | 56% | 45% | 43% | 61% |

Tiles overlap by 20% and are merged with class-aware non-maximum suppression, the same way in Python
(`predict()`) and in the browser (`web/src/lib/yoloDetector.js`). The browser now detects on the
full-resolution frame and sends the server only a 512 px copy; before, it shrank frames to 512 px first.
Busy junctions produce 100+ objects per frame, so the upload API accepts up to 300 per frame.

**Tracking on real drone video.** `scripts/visdrone.py track-eval` scores memory on VisDrone-VID, either with
the true boxes (memory alone) or with `--detector yolo` (the whole chain the app runs), and `--motion`
compensates the drone's own movement between frames.

**Free GPU.** `notebooks/train_visdrone_gpu.ipynb` runs on Kaggle or Colab: full data (6,471 images),
50 epochs, the size/tiling sweep, export with Fast and Thorough modes, and both tracking evaluations on
VisDrone-VID. It produces one file; install it with
`python scripts/import_detector.py vigil-detector.zip`, then `python scripts/build.py` and push.

## Rules in plain English, and what-if testing
Console → **Rules** (`agent/custom_rules.py`, `/api/rules/*`).
- **Write a rule** the way you'd tell a guard: "alert me if anyone is near the shed after 9 pm", "tell me
  when a red truck comes back", "an unknown car parked in visitor parking between 10 pm and 6 am". A free LLM
  drafts it when a key is set, otherwise a built-in parser handles common phrasings. Either way the draft is
  checked against a strict schema (object types, zones, actions, colours, vehicle types, times, durations,
  visit counts), so a model can never add a rule the engine does not understand; anything else is refused
  with a plain reason. The page shows the rule back as one sentence.
- **What-if:** before a rule goes live, every scenario is run with and without it (about half a second), and
  the page lists each alert it would add or remove, marked "correct alert lost" or "false alarm gone" against
  the hand-written answers, with precision, recall and F1 before and after. The same works for the built-in
  rules: change a threshold, time window or severity, or switch a rule off, and see the effect. For example,
  raising the loitering threshold from 3 to 10 minutes loses 3 correct alerts (recall 100% → 85%).
- **Switch it on:** your rules apply to new live runs and streams, like owner feedback; saved runs and the
  published evaluation never change.

## Live video: analyse a clip, camera or screen as it plays
Console → **Live video**. Choose a video file, a camera (webcam, phone, capture card) or a shared
screen or window (e.g. the drone controller mirrored to the computer, or a live stream in another tab),
optionally draw areas on a still, and start. Nothing is uploaded up front.

- **Fast eyes, in the browser:** every frame the detector draws a labelled box on each object it knows.
  "Both" (default) runs the VisDrone-trained YOLOv8n for people and vehicles seen from above plus the
  standard YOLOv8n for 80 everyday object types (animals, bags, knives, bicycles…). Files are read from a
  hidden copy playing just ahead, so boxes sit on their objects; live sources trail by one detector pass.
- **The agent, on the server, live:** about once a second the boxes, a small frame, the drone's estimated
  motion and the picture's brightness go to `POST /api/live/{id}/frames`; the scene engine answers with log
  lines and alerts, which appear the moment the video reaches them.
- **A brain that understands what it sees:** every few seconds a keyframe goes to a free vision-language
  model (`agent/vision.py`: Gemini, then Groq). It describes the scene, names any object with a box, and
  reports events from a fixed list (fire, smoke, weapon, fight, fall, crash, medical, flood, climbing,
  trespass, vandalism, theft, suspicious object, crowd panic, hazard, wildlife). Its answer is cleaned to a
  strict contract; events under 60% confidence are logged, not alerted. A shared cap
  (`VISION_PER_MINUTE`, default 10) keeps the free quota safe. Without a key everything else still works.
- **Alert logic for any video** (`config/scene_rules.yaml`):

| Kind | Rules |
|---|---|
| People | loitering, running, several people running at once (scatter or chase), a person lying still where people normally appear upright (possible fall), gatherings, very large crowds, movement after hours |
| Objects and vehicles | bag or suitcase left with nobody near, knife or bat seen in consecutive frames, animals (wild ones raised higher), a vehicle that stopped after driving |
| Your areas | person in a restricted area, vehicle stopped in a no-parking area, anything entering a watch area |
| The footage | poor visibility (too dark or flat for 3 s) |
| Vision model | any of the event types above, with its own severity |

- **Stop and save:** the session becomes a run (`POST /api/live/{id}/finish`), so Replay (with the
  stitched map), Overview, Alerts, the frame index and Ask all work on it; a file is kept in the browser
  for replay with live tracing.

Detector weights: YOLOv8n by Ultralytics (AGPL-3.0), standard COCO weights and our VisDrone fine-tune.

## Real footage: scene mode (uploads and saved real runs)
Scenarios describe a known house. Real video does not, so real footage runs through a separate engine,
`agent/scene.py`, that builds everything from the clip itself. The scenarios are untouched.

Console → Real video → drop a clip, optionally **draw areas on its first frame** (restricted, no parking,
watch), and choose the clock time (used only for after-hours alerts).

- **In the browser:** one frame a second (up to 180), detected at full resolution by the drone-trained
  YOLOv8n (or COCO-SSD). The drone's own motion between frames (pan, zoom, or a cut to a new view) is
  estimated by a coarse-to-fine image-alignment search (`web/src/lib/motion.js`). Only 512 px JPEGs,
  boxes and motion are sent; your original clip stays in the browser (IndexedDB) for replay.
- **On the server (`agent/scene.py`):** every frame is placed on one ground plane from the motion, so the
  frames form a **mosaic map** of the area the drone covered and positions are comparable while it moves.
  Areas are the ones you drew, otherwise a grid fixed to the ground ("bottom right", "lower left (new
  ground)"). Objects are tracked by position after removing drone motion. Behaviour is measured in body
  lengths and seconds, so the rules work at any altitude or zoom:

| Rule (`config/scene_rules.yaml`) | Fires when |
|---|---|
| `V_RESTRICTED` | a person is inside an area you marked restricted (critical after hours) |
| `V_LOITER` | a person stays within 1.5 body heights of one spot for 20 s |
| `V_NO_PARKING` | a vehicle stays put for 20 s inside a no-parking area |
| `V_RUNNING` | a person moves at over 2.2 body heights a second for two samples |
| `V_GATHERING` | 6+ people in an area that is wholly in view, at least twice its usual count (people revealed by panning don't count) |
| `V_AFTER_HOURS` | people moving through the scene between 22:00 and 05:00 |
| `V_WATCH_AREA` | anything enters an area you marked watch (one alert per area, counting entries) |

  Logs describe this video in video time ("0:40 Silver car #4 has been stopped at Zebra crossing for 32 s",
  "The drone panned right", "13 vehicles and 5 people came into view"), and the agent estimates the
  camera tilt (from how vehicle size changes down the frame), height or zoom changes and separate views.
- **In the console:** Replay plays your real clip with every object traced live by the detector in your
  browser. Boxes stay on their objects: detection runs on a hidden copy of the clip playing about a second
  ahead, each result is stored with the exact video time of its frame, and the visible video draws the
  passes just before and after the frame on screen, interpolated per object, with short trails
  (`web/src/lib/liveTrace.js`). The analysed frames run alongside as photos with the agent's boxes; without
  the clip on the device, the main view shows those frames. Below: the mosaic map with tracks, your areas,
  alerts, the drone's current view and its path. Overview, Alerts, the frame index
  and the incident report use the same map and areas. Positions are estimates from image motion, not GPS.

The saved run "Real footage: the gateway car park" is a VisDrone sequence processed the same way, with
two areas drawn on its first frame. An upload can be saved as a permanent run with
`scripts/import_upload.py`, which keeps its areas, timing and drone motion.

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
| Vigil (memory + rules) | development (8) | 1.00 | 1.00 | 1.00 | 0.00 |
| Vigil | **held-out (5)** | 1.00 | 1.00 | **1.00** | 0.00 |
| Same rules, no memory | development | 0.41 | 0.80 | 0.55 | 0.99 |
| Same rules, no memory | held-out | 0.33 | 0.40 | 0.36 | 0.41 |
| Vigil without typo repair | development | 1.00 | 0.93 | 0.97 | 0.00 |

The development scenarios were written alongside the rules, so read 1.00 there as a regression check.
The first held-out set was written separately and exposed a real weakness (held-out F1 0.91): a courier
waiting at the gate at 22:51 was flagged as loitering, because the rules could not see the delivery van.
A context rule fixed it, and a second held-out set checks both sides, including a "courier" with no van
who must still alert. Thirteen scenarios is a small test set; per-scenario results are in the console
under Evaluation.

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
agent/        schemas, perception (regex + LLM), telemetry, tracker (memory), rules, alerts, analyst,
              response (drone commands), routine, feedback, memory (summaries), index (SQLite),
              evaluate, llm_only, semantic, video, notify, qa (tools, agent, fallback), pipeline
api/          FastAPI: read API, live stream (SSE), sandbox, video jobs, feedback, Q&A; serves the dashboard
config/       property.yaml, rules.yaml, routine.yaml + learned baseline, prompts/, eval history
scenarios/    14 runs: 8 development, 5 held-out with ground truth, 1 real VisDrone sequence
scripts/      build.py, learn_routine.py, train_visdrone.py, visdrone.py, scale_test.py,
              video_ingest.py, import_upload.py, check_providers.py
notebooks/    full VisDrone training on a free Kaggle or Colab GPU
tests/        65 tests: agent, API, live stream, feedback, routine, VisDrone tracking
web/          React + Vite + Framer Motion + three.js dashboard; detector models in public/models
```
