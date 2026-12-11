# Vigil: drone security analyst agent

A prototype for the FlytBase Agentic AI assignment. Vigil watches what a drone sees and turns it into
**memory** (who and what came, how often, for how long) and **judgement** (alerts with evidence, a
reason and one recommended action). It works on two kinds of input:

- **Real drone video**, in two modes. An **uploaded clip** is analysed whole: sampled at a frame a second,
  detected in the browser, tracked and judged on the server, with the vision model called only when the
  scene changes; it ends with a report and a one-sentence summary. A **camera or shared screen** is
  analysed as it plays: boxes on the picture, a log and alerts the moment something happens.
- **Simulated patrols** of one property (text frames plus telemetry), with hand-written ground truth,
  so the agent can be scored.

Everything runs on free tiers. Live demo: <https://vigil-drone-security.onrender.com> (the free
server takes about a minute to wake). The same explanation, with a clickable diagram, is at
[/how](https://vigil-drone-security.onrender.com/how).

## What it does

| The brief asks for | Vigil | Where |
|---|---|---|
| Process telemetry and video frames | Simulated patrols (text + telemetry) and real video (file, camera, screen) | `scenarios/`, `agent/pipeline.py`, `agent/scene.py`, `web/src/lib/liveEngine.js` |
| Identify objects and events, log with context | In-browser detectors (people and vehicles from above, plus a watch list of 73 things found by name), a vision-language model, memory across frames → *"Blue Ford F150 spotted at garage, 12:00"*, *"0:16 In view: 27 vehicles (2 moving, 22 parked); 11 people"* | `agent/tracker.py`, `agent/vision.py` |
| Security alerts from predefined rules | 12 house rules and 19 footage rules in YAML, plus rules you write in plain English | `config/rules.yaml`, `config/scene_rules.yaml`, `agent/custom_rules.py` |
| Frame-by-frame index, query by time or object | SQLite + FTS5; filters, meaning search and follow-up questions | `agent/index.py`, `GET /api/runs/{id}/frames?object=truck` |
| Tests | 139 tests (agent, footage engine, vision contract, API, live sessions) and an evaluation gate in CI | `tests/`, `.github/workflows/ci.yml` |
| AI-generated component | the rules engine, generated from the YAML spec and then corrected | `agent/rules.py`, `PROMPTS.md` |
| Dashboard (optional) | Live video, replay (recorded or live again), map, alerts, visitors, index, Ask, rules, evaluation | `web/` |
| One-sentence summary (optional) | every run | `agent/memory.py`, `agent/scene.py` |
| Follow-up questions (optional) | Ask anything: about a run (tool-calling agent with frame citations) or about Vigil itself, its models and the website (a built-in guide); rule-based fallback for both | `POST /api/ask`, `agent/qa/`, `config/guide.md` |

## Architecture

Two engines share the same memory, alert manager, response and index. The **house engine**
(`AgentSession`) runs the simulated property, with known zones and telemetry. The **footage engine**
(`SceneSession`) runs real video: it builds its own map and areas from the clip.

```mermaid
flowchart LR
  subgraph BR["In the browser"]
    SRC["Video file, camera<br/>or shared screen"]
    DET["Detectors, ONNX Runtime Web<br/>drone-trained YOLOv8n<br/>+ watch list (YOLO-World)"]
    MOT["Drone motion estimate<br/>pan, zoom, cut"]
    SRC --> DET
    SRC --> MOT
  end

  SIM["Simulated patrols<br/>text frames + telemetry<br/>scenarios/*.yaml"]
  STR["Scenario stream<br/>SSE, or typed frames"]

  subgraph SRV["Server: FastAPI (api/main.py)"]
    direction TB
    LS["Live session or video job<br/>/api/live/*, /api/video/jobs"]
    VIS["Vision model<br/>OpenRouter, Gemini, Groq<br/>agent/vision.py"]
    subgraph ENG["Agent engines (agent/)"]
      direction TB
      SC["Footage engine<br/>ground-plane map, areas<br/>19 footage rules"]
      HS["House engine<br/>perception, telemetry<br/>12 house rules + context"]
      MEM["Memory<br/>entities, visits, dwell"]
      AM["Alert manager<br/>dedupe, escalate, resolve"]
      AN["Analyst + drone response<br/>reason, one action, command"]
      SC --> MEM
      HS --> MEM
      MEM --> AM
      AM --> AN
    end
    QA["Ask<br/>tool-calling Q&A"]
  end

  DB[("Index<br/>SQLite + FTS5")]
  UI["Console<br/>React + Vite"]
  TG["Telegram<br/>optional"]

  subgraph CTX["Context"]
    LLM["Free LLMs<br/>Gemini, Groq, cached"]
    RT["Learned routine"]
    FB["Owner feedback,<br/>your own rules"]
  end

  subgraph OFF["Offline: laptop or CI"]
    B["build.py<br/>run + score scenarios"]
    TR["train_visdrone.py<br/>fine-tune, sweep, ONNX"]
    CI["GitHub Actions<br/>tests + eval gate"]
  end

  DET -- "boxes ~1/s (live)<br/>or the whole clip (upload)" --> LS
  MOT --> LS
  SRC -- "frames for the vision model" --> LS
  LS --> SC
  LS -- "on events" --> VIS
  VIS -- "scene, vehicle count,<br/>objects, events" --> SC
  SIM --> HS
  STR --> HS
  LLM -.-> HS
  LLM -.-> AN
  RT -.-> MEM
  FB -.-> AM
  ENG -- "writes every frame" --> DB
  DB --> QA
  LLM -.-> QA
  SRV --> UI
  AN --> TG
  B -- "seed DB, saved runs, metrics" --> DB
  TR -. "model.onnx" .-> DET
  CI -. "deploy" .-> SRV
```

| Part | What it does | Where |
|---|---|---|
| Detectors | A YOLOv8n fine-tuned on VisDrone (small people and vehicles from above) and the **watch list**: an open-vocabulary YOLO-World model taught 73 things by name (weapons, tools, ladders, bags, animals, unusual vehicles…). "Both" merges them; the standard 80-class YOLOv8n is the fallback. A vehicle counts only at 50% confidence or more. All run in the browser. | `web/src/lib/yoloDetector.js`, `config/watchlist.yaml`, `web/public/models/` |
| Drone motion | A coarse-to-fine image alignment between frames: pan, zoom or a cut to a new view. | `web/src/lib/motion.js` |
| Live session | About once a second: boxes, a 512 px frame, the motion and the picture's brightness go to the agent, which answers with log lines and alerts at once. | `web/src/lib/liveEngine.js`, `/api/live/{id}/frames` |
| Video job | An uploaded clip: every sampled frame (boxes, a 640 px JPEG, the motion) in one request; the server runs the footage engine over the whole clip and plans the vision model's looks. | `web/src/pages/console/UploadAnalyze.jsx`, `agent/video.py`, `POST /api/video/jobs` |
| Vision model | A one-sentence scene description, a vehicle count that vetoes the detector's cars in scenes with none, boxes for anything the detectors can't name, events from a fixed list (fire, smoke, explosion, weapon, fall…); a gun or knife named as an object also counts as a weapon. On uploads it looks only when something changes (`VisionPlan`: first frame, new kind of object, new view, area change, or 10 s), decided before the frame is processed so its answer applies to that frame; on live video every few seconds. Providers in order (`VISION_ORDER`): OpenRouter (e.g. NVIDIA Nemotron 3.5 Super VL, free), Gemini Flash models, Groq; a used-up quota rests that model until it resets. | `agent/vision.py`, `agent/video.py`, `/api/live/{id}/look` |
| Footage engine | Places every frame on one ground plane, so the frames form a map of the ground covered and a parked car keeps its identity while the drone pans; areas you drew or a ground grid; behaviour in body lengths and seconds. When the vision model counts no vehicles in a scene that is not a road or car park, it leaves the detector's vehicles out (logged as Held back) and tells the live view and Replay to stop drawing them. | `agent/scene.py`, `config/scene_rules.yaml` |
| House engine | Text frames to typed detections (LLM with a strict schema, or a typo-tolerant parser); telemetry checks (battery, signal, geofence, altitude). | `agent/pipeline.py`, `agent/perception/`, `agent/telemetry.py` |
| Memory | Matches detections to entities (by position for video, by make, model and colour for text, people only by clothing within one session); opens and closes visits; times dwell. | `agent/tracker.py` |
| Rules | YAML rules decide every alert; context, owner feedback and your own plain-English rules adjust them. | `config/`, `agent/rules.py`, `agent/custom_rules.py` |
| Alert manager | One alert per subject and rule; repeats update it, persistent ones escalate, minor ones resolve on exit. | `agent/alerts.py` |
| Analyst + response | A reason and one action per new or escalated alert (LLM or fact template, may raise severity, never lower it), and a simulated drone command. | `agent/analyst.py`, `agent/response.py` |
| Index | Every frame, detection, entity, visit, event, alert and summary, written as it happens; full-text search. | `db/schema.sql`, `agent/index.py` |
| Ask | Questions about a run are answered only through tools over the index, citing frames; questions about Vigil itself (how to use it, models, rules, privacy, limits, troubleshooting) from a built-in guide of about 40 sections. With a key a model picks the tools; without one, a router decides which kind of question it is. | `agent/qa/`, `config/guide.md` |

### Camera or screen, step by step

```mermaid
sequenceDiagram
  autonumber
  participant V as Camera or shared screen
  participant B as Browser (detectors + motion)
  participant S as Server (live session)
  participant E as Footage engine
  participant M as Vision model
  participant C as Console
  V->>B: every frame
  B->>C: boxes drawn on the picture
  B->>S: ~1/s boxes, small frame, drone motion, brightness
  S->>E: place on the ground map, track, apply footage rules
  E-->>C: log lines and alerts, shown when the video reaches them
  B->>S: every few seconds, a keyframe
  S->>M: what is in this frame?
  M-->>S: scene, objects with boxes, events with confidence
  S->>E: events ≥ 60% confident become alerts, the rest are logged
  E-->>C: scene description, dashed boxes, vision alerts
  C->>S: Stop: save as a run (or discard it, from Replay)
```

### Uploaded video, step by step

```mermaid
sequenceDiagram
  autonumber
  participant F as Video file
  participant B as Browser
  participant S as Server (video job)
  participant E as Footage engine
  participant M as Vision model
  participant C as Console
  F->>B: sample the whole clip, 1 frame a second (up to 180)
  B->>B: drone YOLOv8n at 960 px (tiles for people only) + watch list at 640 px; vehicles only at ≥ 50%; drone motion
  B->>S: POST /api/video/jobs: boxes, a 640 px JPEG and the motion for every frame
  loop every frame
    alt first frame, new kind of object, new view, area change, or 10 s since the last look
      S->>M: what is in this frame? (cached by image, ≥ 3 s apart, ≤ 40 per video)
      M-->>S: scene sentence, vehicle count, objects, events
      S->>E: no vehicles counted (and not a road)? leave the detector's vehicles out from this frame on
    end
    S->>E: place on the ground map, track, apply the 19 footage rules
    S->>E: the vision sentence replaces the frame's description; its events go to the rules
  end
  S-->>C: report: frames, detections, objects, alerts, looks and why, one sentence
  C->>C: Replay with the map, Alerts, Frame index, Ask
```

When a provider's free quota runs out, that model rests until its quota resets and the next in
`VISION_ORDER` takes over; if all are resting, the remaining frames are analysed without it and the report
says how many were skipped and why.

### Simulated patrols, step by step

The house engine runs the same ten steps for every frame (about 0.3 ms per frame without language models):

1. **Frame arrives:** a text description with zone, altitude, battery and drone state.
2. **Perception:** the frame becomes typed detections.
3. **Telemetry check:** a drone in trouble is flagged even on an empty frame.
4. **Memory:** each detection is matched to an entity; arrivals, returns, moves and departures are logged.
5. **Routine check:** arrivals that are rare for this zone and hour become "unusual" insights (no alert).
6. **Rules:** observations are tested against the twelve rules; context and feedback can hold one back.
7. **Alert manager:** a hit opens or updates one alert per subject.
8. **Analyst and response:** reason, one action, a drone command, optionally a phone alert.
9. **Index and notes:** everything is written at once; rolling notes keep summary cost flat.
10. **Answers:** Ask searches only this index and cites frames.

### Ways in

| Path | Steps |
|---|---|
| Video file | Console → Live video → Video file → optional areas → Analyse the video → the whole clip, about a frame a second (up to 180): accurate detection in the browser (960 px, tiles only for people, vehicles only at 50% or more, plus the watch list) → `POST /api/video/jobs` → tracking and footage rules; the vision model only on events (first frame, a new kind of object, a new view, an area change, or 10 s; at least 3 s apart; at most 40 per video; cached by image) → a report, and the run in Replay, Alerts and Ask |
| Camera or screen | Console → Live video → Camera or Screen → optional areas → Start → boxes, log, alerts and vision notes as it plays → Stop and save |
| Replay | Any footage run → **Recorded analysis** (clip with live-traced boxes, analysed frames, map, log, alerts) or **Live** (the clip analysed again as it plays, kept as a new run only if you ask) |
| Saved runs | scenario YAML → `build.py` runs the agent → seed DB, run files, metrics → the console replays them instantly |
| Scenario stream | Replay → Live on the server → `GET /api/stream/{scenario}` → one frame per tick over server-sent events |
| Questions | Ask → Gemini or Groq picks tools (`search_frames`, `list_alerts`, `count_objects`, `search_guide`, …) → answer cites frames, or guide sections for questions about the app |

Analysed footage is listed on the Live video page and in the run picker ("Analysed on this server"),
kept for `RUN_KEEP_HOURS` (24 by default) on the free server, and indexed again on demand after a
restart. The original clip stays in your browser (IndexedDB, newest four) for replay.

## Alert logic for any video

Footage rules (`config/scene_rules.yaml`) measure behaviour in body lengths and seconds, so they work
at any altitude or zoom:

| Kind | Rules |
|---|---|
| People | loitering (20 s within 1.5 body heights), running, several people running at once, a person lying still where people normally appear upright (possible fall), gatherings (counted only in areas wholly in view), very large crowds, movement after hours (only when the recording time is known) |
| Objects and vehicles | a bag or suitcase left with nobody near, a possible weapon (gun, rifle, knife, machete, axe, crowbar, sledgehammer, bat, chainsaw), signs of intrusion (ladder, rope, bolt cutters, balaclava, mask, broken window, damaged fence, open gate, another drone), hazards (gas cylinder, fuel can, barrel, fallen tree, debris, garbage pile), emergency vehicles, animals (wild ones raised higher), a vehicle that stopped after driving; each object alert needs two frames in a row |
| Your areas | a person in a restricted area, a vehicle stopped in a no-parking area, anything entering a watch area |
| The footage | poor visibility (too dark or flat for 3 s) |
| Vision model | fire, smoke, weapon, fight, fall, crash, medical emergency, flood, climbing, trespass, vandalism, theft, suspicious object, crowd panic, hazard, wildlife, each with its own severity |

The log describes the video in video time: arrivals and departures (grouped when the drone moves on),
what the drone did ("panned right", "switched to a new view"), and every ten seconds a scene line such
as *"In view: 27 vehicles (2 moving, 22 stopped or parked, 3 just arrived); 11 people (3 walking or
moving, 4 standing still, 4 just arrived)."* A downloaded clip's file date is the download time, so the
recording time starts as "not known" and no after-hours alert is raised unless you set it.

## The watch list: detecting more than people and vehicles

A fixed-class detector only knows its classes, and the standard 80 were learned from ground-level photos,
so seen from above it finds little besides cars and people. Vigil adds an **open-vocabulary** detector,
YOLO-World (YOLOv8s-worldv2), given a list of names in `config/watchlist.yaml`:

| Group | Names | What the agent does |
|---|---|---|
| Weapons | gun, rifle, knife, machete, axe, crowbar, sledgehammer, baseball bat, chainsaw | possible-weapon alert |
| Intrusion | ladder, rope, bolt cutters, balaclava, face mask, broken window, damaged fence, open gate, drone | sign-of-intrusion alert |
| Hazards | gas cylinder, fuel can, oil barrel, fallen tree, debris, garbage pile, tire, cable | hazard alert |
| Emergency | ambulance, police car, fire truck | emergency-vehicle alert |
| Bags | backpack, suitcase, duffel bag, handbag, cardboard box, package, plastic bag, trash bag | tracked; unattended-bag rule |
| Animals | dog, cat, cow, horse, goat, monkey, snake, bird, wild boar, deer | tracked; animal rule |
| Vehicles | boat, tractor, excavator, crane, forklift, airplane, helicopter, train, scooter, skateboard, shopping cart, wheelbarrow | tracked like vehicles |
| Objects | tent, traffic cone, barrier, camera, tripod, pallet, umbrella, fire extinguisher, tool box, helmet, flashlight, shovel, hammer, wheelchair | tracked and logged |

`python scripts/export_watchlist.py` bakes the names into the model (their CLIP text embeddings, so the
browser needs no text model) and exports it to ONNX (51 MB, downloaded once and cached). What testing showed:

- **Seen from above it needs the everyday words too.** Without "car", "van" or "bicycle" in its list, it
  called cars "boat", "police car" or "spray paint can". The list therefore includes such words; the app
  drops their boxes (the drone-trained detector already covers them), and in "Both" mode any watch-list box
  sitting on a vehicle the drone detector found is dropped too. Each group has its own threshold.
- **On 300 VisDrone validation images**, after those fixes, it found umbrellas, backpacks, handbags,
  traffic cones, bags, a tent and a ladder, with no weapon, hazard or emergency false alarms.
- **It cannot see fire or smoke:** on 90 fire photos it found none at any score, with any vocabulary. Fire
  has no fixed shape. Fire, smoke and floods come from the vision model instead, and are not in the list.
- **Speed:** it runs on every other detector pass, its boxes carried over in between. On a 2-core test
  machine "Both" went from 0.4 to 0.8 passes a second; laptops are typically several times faster.

## Drone-trained detector

Standard detectors miss most objects seen from a drone. `scripts/train_visdrone.py` fine-tunes YOLOv8n on
VisDrone-DET, sweeps input size and tiling, and exports to ONNX for the browser. Same model, different ways
of looking at a frame (548 validation images, IoU 0.5, people and vehicles, best threshold for each, 2-core CPU):

| Setting | Time | Precision | Recall | Small objects found | People found | F1 |
|---|---|---|---|---|---|---|
| 640 px (live video) | 79 ms | 63% | 44% | 30% | 29% | 52% |
| 960 px | 139 ms | 72% | 50% | 38% | 36% | 59% |
| 640 px + 2×2 tiles | 356 ms | 71% | 52% | 39% | 38% | 60% |
| 960 px + 2×2 tiles | 694 ms | 69% | 58% | 48% | 45% | **63%** |
| 640 px + 3×3 tiles | 709 ms | 66% | 56% | 45% | 43% | 61% |

**Invented objects.** The sweep scores urban VisDrone images, where cars really are everywhere, so it hides
how often a setting invents objects. `python scripts/train_visdrone.py fp-bench` runs each setting on
validation patches that touch no labelled object: with 2x2 tiles the model invented **1.6 vehicles per empty
patch** (conf 0.25), without tiles 0.2 (conf 0.3), and the invented ones mostly persist when the view shifts,
so a two-frame check would not remove them. Uploaded video therefore runs the accurate mode with tiles **only
for people** (who need them: recall 0.40 against 0.27 without) and the whole frame for vehicles.

**Vehicles need 50% confidence.** Even without tiles, empty roads, roofs and shadows still became cars and
trucks, so everywhere (live, uploads, replay, and again on the server) a vehicle is shown, tracked and logged
only when the detector is at least 50% sure. On the same empty patches (960 px, 110 images):

| Vehicle threshold | Invented per empty patch | Recall | Precision |
|---|---|---|---|
| 0.30 (before) | 0.21 | 0.51 | 0.86 |
| 0.40 | 0.09 | 0.44 | 0.92 |
| **0.50 (now)** | **0.06** | 0.37 | **0.96** |

The cost is about a third fewer real vehicles found, mostly tiny, far-away ones. On the street test clip the
tracked vehicles fell from 54 to 36 with people unchanged (128). The floor is `VEHICLE_MIN` in
`web/src/lib/yoloDetector.js` and `VEHICLE_MIN_SCORE` on the server.

**The vision model checks the detector's vehicles.** A confidence floor cannot catch a detector that is
confidently wrong: on a night fire-show clip, filmed low over a crowd, it called people and lanterns cars at
50-71%. The vision model now also returns a vehicle count. When it counts none, and its description is not of
a road, street or car park (where a 0 is more likely a miss of small cars), the detector's vehicles are left
out from that frame until a later look sees one; the log says so ("Held back"), the report counts them, and
Replay and the live view stop drawing them. The look is made before the frame is processed, so the first
frame is covered too. Without a vision model nothing changes.

Live video uses 640 px to keep up with playback. Tiles overlap by 20% and are merged with class-aware
non-maximum suppression, the same way in Python and in the browser.

```bash
python scripts/train_visdrone.py prepare --zips data/zips --out data/VisDrone-yolo
python scripts/train_visdrone.py train --data data/VisDrone-yolo --epochs 10 --device cpu   # or --device 0
python scripts/train_visdrone.py sweep --model runs/vigil-visdrone/weights/best.pt --data data/VisDrone-yolo \
       --configs 640,960,640+2x2,960+2x2,640+3x3
python scripts/train_visdrone.py export --model runs/vigil-visdrone/weights/best.pt --imgsz 960 --from-sweep sweep
```

`notebooks/train_visdrone_gpu.ipynb` does the full training, the sweep and the tracking evaluation on a free
Kaggle or Colab GPU; install its output with `python scripts/import_detector.py vigil-detector.zip`.
`scripts/visdrone.py track-eval` scores memory on VisDrone-VID (1.5 GB download) and fills the VisDrone
section of the Evaluation page.

## Rules in plain English, and what-if testing

Console → **Rules**. Write a rule the way you'd tell a guard ("alert me if anyone is near the shed after
9 pm"). A free LLM drafts it, or a built-in parser for common phrasings; either way it is checked against
a strict schema, so a model can never add a rule the engine does not understand. Before it goes live,
every scenario runs with and without it and the page lists each alert it would add or remove, with
precision, recall and F1 before and after. The built-in rules can be tuned the same way. Your rules and
owner feedback apply to new live runs and streams; saved runs and the published evaluation never change.

## Results (simulated patrols, deterministic build, no API keys)

| Mode | Set | Precision | Recall | F1 | False alerts / hour |
|---|---|---|---|---|---|
| Vigil (memory + rules) | development (8) | 1.00 | 1.00 | 1.00 | 0.00 |
| Vigil | **held-out (5)** | 1.00 | 1.00 | **1.00** | 0.00 |
| Same rules, no memory | development | 0.41 | 0.80 | 0.55 | 0.99 |
| Same rules, no memory | held-out | 0.33 | 0.40 | 0.36 | 0.41 |
| Vigil without typo repair | development | 1.00 | 0.93 | 0.97 | 0.00 |

The development scenarios were written alongside the rules, so 1.00 there is a regression check. The first
held-out set exposed a real weakness (held-out F1 0.91: a courier waiting at the gate was flagged as
loitering because the rules could not see the delivery van); a context rule fixed it, and a second held-out
set checks both sides. Thirteen scenarios is a small test set; per-scenario results are under Evaluation.
Real footage has no ground truth here: its rules are covered by tests on constructed tracks.

## Run it locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-api.txt
cp .env.example .env            # optional: free Gemini / Groq keys
python scripts/build.py         # runs all scenarios: db/seed.sqlite, web/public/data, metrics
python -m pytest -q             # 139 tests
cd web && npm ci && npm run build && cd ..
uvicorn api.main:app --port 8000   # open http://localhost:8000
```

For frontend work, `npm run dev` in `web/` proxies `/api` to port 8000. With keys set,
`python scripts/check_providers.py` checks them and `python scripts/build.py --llm` adds LLM perception and
explanations; outputs are cached in `cache/*.jsonl`, so rebuilding costs no API calls.

### Settings (all optional)

| Variable | Use |
|---|---|
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Free Gemini key and a Flash model id: LLM steps and the vision model |
| `GEMINI_VISION_MODEL`, `GEMINI_VISION_FALLBACKS` | A different model for vision; models tried in turn when it is overloaded (default `gemini-3.7-flash,gemini-2.5-flash`) |
| `GROQ_API_KEY`, `GROQ_MODEL`, `GROQ_VISION_MODEL` | Backup provider |
| `VEHICLE_MIN_SCORE` | Lowest detector confidence at which a vehicle counts (default 0.5) |
| `OPENROUTER_API_KEY`, `OPENROUTER_VISION_MODEL` | A free OpenRouter vision model, e.g. `nvidia/nemotron-3.5-super-vl:free`; asked first (`VISION_ORDER`), with Gemini and Groq behind it |
| `VISION_PER_MINUTE` | Shared cap on vision calls (default 10) |
| `VISION_MAX_PER_VIDEO`, `VISION_EVERY_S`, `VISION_MIN_GAP_S` | Uploaded video: at most 40 vision looks, one at least every 10 s when nothing changes, never closer than 3 s |
| `RUN_KEEP_HOURS` | How long analysed footage stays on the server (default 24) |
| `GEMINI_EMBED_MODEL` | Embeddings for "Describe it" search (otherwise a security vocabulary) |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | High and critical alerts to a phone |

## Deploy free on Render

1. Push the repository to GitHub (with `db/seed.sqlite`, `cache/` and `web/public/data`).
2. Render → New → Blueprint → pick the repo. `render.yaml` creates one free Docker web service that serves
   the dashboard and the API.
3. Add keys in the Render dashboard (never in the repository).
4. Free services sleep after 15 idle minutes; the dashboard shows "Agent waking up" and keeps working from
   the saved runs. `.github/workflows/keepalive.yml` pings `/health` every 10 minutes.

## Also in it

- **Owner feedback:** on any alert, "I know this vehicle" registers it and "False alarm here" silences that
  rule for that kind of object in that zone; Settings lists everything learned, with undo.
- **Unusual for the hour:** a routine learned from four weeks of simulated patrols flags sightings seen on
  under 10% of days, as context rather than alerts. Ask "anything unusual?".
- **Meaning search:** Frame index → "Describe it".
- **Incident report:** a printable page per run, saved as PDF from the browser.
- **Saved footage:** a VisDrone validation sequence processed by the footage engine ships with the project;
  any analysed run can be downloaded from the Live video page and added with `scripts/import_upload.py`.
- **Scale test:** `python scripts/scale_test.py` runs a full day for 1, 5 and 20 drones; one worker handles
  about 1,400 frames a second.
- **Guided tour:** "Take the tour" walks through the console.
- **Batch API:** `POST /api/video/jobs` takes up to 180 pre-detected frames at once, for scripts.
- **Offline video:** `scripts/video_ingest.py` runs YOLO and a local or hosted captioner on a laptop.

## Design decisions and limits

- **Rules decide, models describe.** Alerts are deterministic and testable. The LLM writes reasons, the vision
  model reports what it sees through a strict contract, and its events alert only above 60% confidence.
- **The browser does the heavy vision.** Detection runs on the visitor's device, so the free server needs no
  GPU and only small frames leave the browser.
- **Entity vs visit.** "Blue F150 entered twice" is one entity with two visits. People are matched only within
  one session and only by clothing; no faces, no number plates.
- **Every model step has a fallback.** No key: the parser, fact templates and the query router; answers say
  which produced them.
- **Limits:** the watch list only finds names on its list, from above some look alike (a bin and a can),
  and it cannot see fire; a browser cannot open a drone's RTMP/RTSP feed directly (share the controller's screen instead);
  live camera and screen boxes trail the picture by one detector pass; the vision model can be wrong, and on free
  quotas it may skip frames (the report says how many); positions on the footage map come from image motion, not GPS; the free server
  keeps footage for a day and loses it on restart.
- **At fleet scale:** one queue per drone, stateless workers keyed by property, tracker state in Redis,
  Postgres + pgvector instead of SQLite.

## Layout

```
agent/        pipeline (house engine), scene (footage engine), vision, tracker (memory), rules, custom_rules,
              alerts, analyst, response, telemetry, perception/, routine, feedback, memory (summaries),
              index (SQLite), qa/ (tools, agent, fallback), video, evaluate, llm_only, semantic, notify
api/          FastAPI: live sessions, recent runs, read API, stream (SSE), sandbox, rules, feedback, Q&A;
              serves the dashboard
config/       property, house rules, footage rules, watch list, the Ask guide, routine + learned baseline, prompts
scenarios/    14 runs: 8 development, 5 held-out with ground truth, 1 real VisDrone sequence
scripts/      build, export_watchlist, train_visdrone, visdrone, import_detector, import_upload, learn_routine, scale_test,
              video_ingest, check_providers
notebooks/    full VisDrone training on a free Kaggle or Colab GPU
tests/        139 tests
web/          React + Vite dashboard; src/lib holds the detectors, live engine, motion and tracing;
              public/models holds the ONNX detectors (drone-trained, watch list, 80-class fallback)
```
