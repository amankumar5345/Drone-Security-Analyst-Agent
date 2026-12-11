# Vigil guide

The built-in guide that Ask answers from when a question is about the app rather than about a run.
Each section: a "## " title, an optional "keywords:" line, then a short answer. Keep sections short and
true to the code; tests check that Ask finds the right section for common questions.

## What is Vigil?
keywords: about, overview, purpose, what does this app do, project, introduction, flytbase, assignment
Vigil is a drone security analyst agent. It watches what a drone sees, remembers who and what came and for how long, and raises alerts with evidence, a reason and one recommended action. It works on real drone video (a file, a camera or a shared screen, analysed as it plays) and on simulated patrols of one property, which come with hand-written answers so the agent can be scored. Everything runs on free tiers: the detectors run in your browser, the agent on a free server, and language and vision models on free API quotas.

## How do I get started?
keywords: start, begin, first steps, quick start, tutorial, new user, tour, where to begin, how to use this app, how to use the app, how to use vigil, use the website, help
Open the console and press "Take the tour" for a walk through the main views. To analyse your own footage, go to Live video, choose a video file, a camera or a shared screen, and press Start live analysis. To explore without footage, pick a saved run in the Run picker at the top and open Overview, Replay or Alerts. The How it works page explains the architecture with a clickable diagram.

## How do I analyse a drone video?
keywords: upload, upload a video, upload my video, how to upload, analyse video, analyze, my video, clip, mp4, file, live video page, analyse the video, drop a video, video file
Go to Live video, keep "Video file" selected and drop your clip (MP4, MOV or WebM; 20 to 60 seconds works best). Optionally draw areas on the first frame and choose the detector, frames per second and vision model, then press Analyse the video. The whole clip is analysed about one frame a second (up to 180 frames): every frame goes through the accurate detectors in your browser, the agent tracks each object and applies the footage rules, and the vision model looks only when something changes. A report then shows frames, detections, objects, alerts and vision looks, and the run opens in Replay, Alerts and Ask. Your video never leaves your browser; only small frames and boxes go to the server.

## Can it analyse a live drone feed or a camera?
keywords: live feed, live stream, camera, webcam, rtsp, rtmp, dji, drone controller, real time, screen share, capture card, phone camera
Yes. On Live video choose "Camera" for a webcam, phone camera or capture card, or "Screen or window" to share another window: mirror the drone controller to your computer, or play the drone's live stream in another tab, and share that window. A browser cannot open a drone's RTSP or RTMP stream directly, so screen sharing is the way in. Live sources cannot be read ahead, so their boxes trail the picture by one detector pass.

## What do the areas do?
keywords: draw areas, zones, restricted, no parking, watch area, regions, mark area, first frame
Before starting, you can drag rectangles on the first frame and mark each as restricted (a person inside raises an alert, critical after hours), no parking (a vehicle staying put raises an alert) or watch (anything entering is reported once per area). Areas are fixed to the ground, so they stay in place while the drone pans. Without areas, the scene is split into a grid ("bottom right", "lower left (new ground)") and every other rule still works.

## What is the recording time for?
keywords: clock time, start time, after hours, recording time, not known, night, when it was recorded, time field
The recording time is used only for after-hours alerts (people moving between 22:00 and 05:00). A downloaded clip's file date is the download time, not when it was filmed, so for recent files the time starts as "Not known" and no after-hours alert is raised. Untick "Not known" and type the real start time if you know it. Without a known time, logs and pages show time into the video (m:ss) instead of the clock.

## Which detector should I choose?
keywords: detector option, both, drone view only, everyday objects, which detector, choose model, settings detector
Both (the default) runs the drone-trained detector for people and vehicles plus the watch list, which finds 73 more kinds of thing by name; it is the most complete and the slowest. "Drone view only" runs just the drone-trained detector: the fastest, for people and vehicles seen from above. "Everyday objects only" runs the standard 80-class model, which suits ground-level footage.

## What models does Vigil use?
keywords: models, ai models, which model, yolo, yolov8, yolo-world, gemini, groq, llm, vision model, neural network, machine learning, ai
Detection runs in your browser with ONNX Runtime: a YOLOv8n fine-tuned on VisDrone drone imagery for people and vehicles, YOLO-World (an open-vocabulary detector) for the watch list, and the standard 80-class YOLOv8n as a fallback. A free vision-language model (NVIDIA Nemotron VL through OpenRouter, then Gemini Flash models, then Groq) describes the scene and reports events such as fire or a fall: on an uploaded video only when something changes, on live video every few seconds. Language models (Gemini, then Groq) write alert explanations and answer questions in Ask when a key is set. Alerts themselves are decided by readable rules, not by a model.

## What is the drone-trained detector?
keywords: visdrone, fine-tuned, yolov8n, people and vehicles, small objects, accuracy, accurate, how accurate, how good is the detector, f1, precision, recall, training
It is a YOLOv8n fine-tuned on VisDrone, a dataset of real drone images, because standard detectors miss most objects seen from above. On 548 validation images it reaches an F1 of 52% at 640 px (the live-video setting) and 63% at 960 px with 2x2 tiles; small objects and people are the hardest. It finds pedestrians, cars, vans, trucks, buses, motorbikes, bicycles and tricycles. Training, the size and tiling sweep and the export are in scripts/train_visdrone.py, with a free-GPU notebook in notebooks/.

## What is the watch list?
keywords: watch list, yolo-world, open vocabulary, more objects, detect everything, weapons, ladder, bags, animals, important objects, custom objects, by name
The watch list is an open-vocabulary detector (YOLO-World) taught 73 things by name in config/watchlist.yaml: weapons (gun, knife, axe, crowbar…), signs of intrusion (ladder, rope, bolt cutters, mask, damaged fence, open gate, another drone), hazards (gas cylinder, fuel can, debris, fallen tree), emergency vehicles, bags and boxes, animals, unusual vehicles (boat, tractor, crane, forklift…) and objects (tent, traffic cone, barrier, helmet, tools). It runs with the drone-trained detector in "Both" mode, every other pass to keep up. Weapons, intrusion signs, hazards and emergency vehicles raise alerts after two frames in a row.

## How do I add things to the watch list?
keywords: add object, new class, edit watch list, custom class, export_watchlist, detect new thing, change list
Edit config/watchlist.yaml (add the name to a group, or make a new group with a class, an optional alert and a threshold), then run python scripts/export_watchlist.py, which teaches the model the names and writes web/public/models/yolo-world. Push the change and the app picks it up. The export needs the CLIP text model the first time; a test fails if the list and the model get out of sync.

## Why does it show cars or trucks that are not there, or miss a car?
keywords: fake cars, false cars, phantom vehicles, cars not there, wrong car, false truck, missed car, vehicle threshold, confidence, 50 percent
Seen from above, empty roads, roofs and shadows can look like vehicles to the detector. A vehicle is therefore shown, tracked and logged only when the detector is at least 50% sure, in live video, uploads and replay alike. On drone images with no vehicles this cut invented vehicles from 0.21 to 0.06 per image patch and raised vehicle precision to 96%. The price is that small, far-away vehicles are missed more often: about a third fewer real vehicles are found. The server setting VEHICLE_MIN_SCORE changes the threshold. A detector can also be confidently wrong in scenes unlike its training (at a night fire show it called people and lanterns cars at up to 71%), so the vision model checks it: it counts the vehicles it sees, and when it counts none and the scene is not a road or car park, the detector's vehicles are left out until it sees one. The log shows this as "Held back" and the upload report counts them. This needs the vision model (an OpenRouter, Gemini or Groq key).

## Can it detect fire and smoke?
keywords: fire, smoke, flames, burning, fire detection, smoke detection, wildfire
Yes, through the vision model, not the detectors. Tested on 90 fire photos, the watch-list detector found no fire at any score (fire has no fixed shape), so fire and smoke are left to the vision model, which looks whenever the scene changes (every few seconds on live video) and reports fire, smoke, explosions and floods with a confidence. Events it is at least 60% sure of raise an alert (fire is critical); the rest are logged. The vision model needs a free OpenRouter, Gemini or Groq key on the server.

## When does the vision model look at an uploaded video?
keywords: vision looks, event triggered, how often vision, vision calls, cap, 40 looks, cache, new object, vision quota per video
For a video file, the vision model is not called on every frame. It looks at the first frame, then when a new object appears or an object moves to another area, or after 10 seconds with neither, never closer than 3 seconds apart, and at most 40 times per video (you can choose 15). Answers are cached by image, so analysing the same clip again costs nothing. Frames it does not see keep a description built from the detections, and the report says how many looks were made and why.

## What is the vision model?
keywords: vision model, gemini vision, vlm, vision language model, describe scene, dashed boxes, sees anything, keyframe, scene description
On an uploaded video the vision model looks only when something changes: the first frame, a new kind of object, the drone cutting to a new view, an object moving to another area, or 10 seconds without a look, at least 3 seconds apart and at most 40 looks a video, cached by image; its sentence replaces that frame's description. While live video plays, a keyframe goes every few seconds. The models are tried in order: NVIDIA Nemotron 3.5 Super VL through OpenRouter when that key is set, then Gemini Flash models, then Groq. It returns a one-sentence description of the scene, boxes for objects the detectors cannot name (drawn as white dashed boxes) and events from a fixed list: fire, smoke, weapon, fight, fall, crash, medical emergency, flood, climbing, trespass, vandalism, theft, suspicious object, crowd panic, hazard and wildlife. Its answer is checked against a strict format, a gun or knife it names as an object also counts as a weapon, and a shared per-minute cap protects the free quota.

## Why is the vision model off or not answering?
keywords: vision not configured, vision off, vision model not working, not working, is the vlm working, vlm, gemini key, 503, 429, quota, daily limit, too many requests, busy, overloaded, vision model error, no description, resting
The vision model needs GEMINI_API_KEY and GEMINI_MODEL (a Flash model id from Google AI Studio) set on the server; the Live video page says so when it is missing. If Google is busy (error 503) Vigil retries once, then tries the next backup. If a free quota is used up (error 429), that one rests without spending more requests: a minute for the per-minute limit, or until midnight Pacific time (13:30 in India) for the daily limit; each backup has its own quota, and when all are resting the Live video page says when it will look again. A free Groq key (GROQ_API_KEY and GROQ_VISION_MODEL) adds a separate quota, and server health shows each one's state. Everything else (detectors, tracking, every rule) works without it.

## How does Vigil decide to raise an alert?
keywords: alerts, how alerts work, rules, why alert, decide, alert logic, rule engine, severity
Alerts come from readable rules in YAML, never from a model's guess. Memory supplies the facts (how long someone stayed, how fast they moved, how many visits), each rule tests them, and the alert manager keeps one alert per subject and rule: repeats update it, persistent ones escalate, minor ones resolve when the subject leaves. A language model, or a fact template without a key, then writes the reason and one recommended action, and may raise the severity one level but never lower it. Every alert also gets a simulated drone command.

## Which rules apply to real footage?
keywords: footage rules, scene rules, alert types, loitering, running, fall, crowd, unattended bag, weapon, intrusion, hazard, emergency, visibility, after hours, list of alerts
Nineteen footage rules work on any video, measured in body lengths and seconds so altitude and zoom don't matter: loitering, running, several people running at once, a person lying still (possible fall), gatherings, very large crowds, after hours (only with a known recording time), an unattended bag, a possible weapon, signs of intrusion, hazards, emergency vehicles, animals, a vehicle that stopped after driving, a person in a restricted area, a vehicle in a no-parking area, anything entering a watch area, poor visibility, and events from the vision model. They are in config/scene_rules.yaml.

## Can I write my own rules?
keywords: custom rule, own rule, plain english rule, rules page, what if, backtest, tune, threshold, switch off rule
Yes, on the Rules page. Write the rule the way you'd tell a guard ("alert me if anyone is near the shed after 9 pm"); a free language model, or a built-in parser for common phrasings, turns it into a rule that is checked against a strict schema. Before it goes live, every scenario runs with and without it and the page shows each alert it would add or remove, with precision, recall and F1 before and after. You can also change the built-in rules' thresholds and windows and test the effect. Your rules apply to new live runs and streams; saved runs never change.

## What does the Replay page do?
keywords: replay, playback, recorded analysis, watch again, live mode, play, speed, 4x, frame strip, map
Replay plays a run back. For real footage, "Recorded analysis" plays your original clip (kept in your browser) with people and vehicles traced live, the analysed frames alongside, and below it the map the agent built, its log and its alerts, all following the playhead; speeds are 0.5x to 4x. "Live" analyses the clip again as it plays, with the full detectors and the vision model, and keeps the result as a new run only if you choose Save. For simulated patrols, Replay shows the property plan frame by frame and can stream the run live from the server.

## What is the map on Replay and Overview?
keywords: map, mosaic, ground plane, drone path, footprint, segments, views, stitched map
For real footage the agent estimates how the drone moved between frames (pan, zoom or a cut to a new view) and places every frame on one ground plane, so the frames form a mosaic map of the ground the drone covered. Tracks, your areas, alerts, the drone's current view and its path are drawn on it. A cut starts a new view. Positions come from image motion, not GPS.

## What does the Alerts page show, and what do the feedback buttons do?
keywords: alerts page, evidence, acknowledge, resolve, false alarm, i know this vehicle, real incident, feedback, undo
The Alerts page lists every alert with its evidence frames, the reason, the recommended action and the drone command; you can acknowledge or resolve each one. The feedback buttons teach the agent: "Yes, a real incident" confirms it, "I know this vehicle" registers that vehicle so it stops alerting, and "False alarm here" silences that rule for that kind of object in that area. Feedback applies to new live runs and streams, never to saved runs, and Settings lists everything learned, with undo.

## What is the Visitors page?
keywords: visitors, entities, visits, who came, tracked objects, timeline, people, vehicles
Visitors lists everyone and everything the agent tracked in the run, matched across frames and split into visits, on a timeline. Vehicles are matched by type, colour and position; people only within one session and only by what they wear. Nobody is identified: no faces and no number plates.

## How do I search frames?
keywords: frame index, search, filter, find frames, describe it, meaning search, object search, time search
On Frame index, use Filters to search by object words ("white car", "person"), area, time range or words in the description, or "Describe it" to search by meaning ("anyone acting suspicious near the back"). Searches run on the server's SQLite index (full-text search) and take milliseconds; if the server is asleep they run in your browser from the saved run. Click a row to see the frame and its detections.

## What can I ask in Ask?
keywords: ask, questions, chat, analyst, what can i ask, follow up, how to use ask, question examples
Ask answers two kinds of question. About the selected run: what was seen, how many vehicles or people, when something came back, what happened at a time or place, which alerts were raised and why; answers cite the frames that prove them. About Vigil itself: how to use a page, how the models and rules work, settings, limits and troubleshooting; those answers come from this guide. With a language model key set, a model picks the tools and writes the answer; without one, a built-in router does.

## What is the incident report?
keywords: report, incident report, pdf, print, export, save as pdf, document
Every run has a printable incident report: open it from Overview or Alerts ("Incident report"). It holds the summary, the map or property plan, each alert with its reason, action and evidence, the visitors and the full log. "Save as PDF" opens your browser's print dialog.

## What is the Evaluation page?
keywords: evaluation, metrics, accuracy, precision, recall, f1, held-out, scores, benchmark, testing, how good
Evaluation scores the agent on the simulated patrols, which come with hand-written answers: precision, recall and F1 on eight development and five held-out scenarios, compared with the same rules without memory (F1 1.00 against 0.36 on the held-out set). It also shows how the agent improved, a scale test up to twenty drones, and the drone-trained detector's results. Real footage has no hand-written answers, so its rules are covered by tests instead.

## What is in Settings?
keywords: settings, preferences, theme, dark mode, night mode, speed, motion, server status, learned feedback
Settings shows whether the agent server and the language models are reachable, everything learned from your feedback (with undo) and the rules in force. Display preferences such as the theme and playback speed are remembered in your browser.

## What are the saved runs and scenarios?
keywords: scenarios, saved runs, run picker, simulated patrols, demo runs, hillcrest, main gate, held-out, development
The Run picker at the top lists runs. "Saved runs" are fourteen built-in runs: eight development and five held-out simulated patrols of one property (with zones such as the main gate and the shed), and one real VisDrone drone sequence. "Analysed on this server" lists the live sessions you saved. The simulated patrols use house rules (12 rules about the property); real footage uses the footage rules.

## Where is my footage kept, and for how long?
keywords: privacy, private, is my video private, secure, safe, data, storage, retention, delete, how long, kept, expire, uploaded, upload privacy, security of data, who can see
Your original clip stays in your browser (IndexedDB, the newest four clips) and is never uploaded. During analysis, small frames (512 px live, 640 px for uploads), the boxes and the drone's estimated motion go to the server, and some of those frames go to the vision model if it is on. Saved runs stay on the free server for 24 hours (RUN_KEEP_HOURS), or until it restarts, and are listed under "Analysed on this server". People are never identified: no faces, no number plates.

## Why does the site say "Agent waking up"?
keywords: waking up, slow start, server asleep, offline, cold start, render free, loading, not responding
The server runs on Render's free plan, which sleeps after 15 idle minutes and takes about a minute to wake. While it wakes, the saved runs still work because they are static files; live analysis, Ask and searches start as soon as the server answers. A scheduled ping keeps it awake during review.

## Why don't I see boxes on the video?
keywords: no boxes, boxes missing, boxes wrong, detection not working, boxes lag, boxes late, nothing detected
Boxes appear once the detector has loaded (the first time it downloads 12 to 51 MB, then your browser keeps it). For a file, detection runs on a hidden copy playing slightly ahead, and the lead grows automatically on slower computers, so boxes may take a few seconds to start. For a camera or shared screen, boxes trail the picture by one pass. Very small or blurred objects, very high altitude and fast swooping shots are hard for any detector; hovering or slowly moving shots work best.

## Why is analysis slow?
keywords: slow, performance, lag, fps, passes per second, speed up, laptop, cpu, gpu, webassembly
The detectors run on your computer's CPU through WebAssembly, so speed depends on the machine: the status label shows detector passes per second. "Both" is the slowest because it runs two models (the watch list every other pass); "Drone view only" is the fastest. 720p or 1080p clips are enough; 4K only adds work. Closing other heavy tabs helps.

## How do I save, find again or download a run?
keywords: save run, stop and save, find run, my runs, download run, import, analysed on this server, recent runs
Press Stop and save on Live video (or Save as a new run after Replay's Live mode). Saved runs appear under "Analysed on this server" on the Live video page and in the Run picker, with Replay, Watch live, Alerts, Ask and Download. Download packs the run with its frames into a file you can add to the project permanently with python scripts/import_upload.py, then python scripts/build.py.

## Which API keys do I need, and are they free?
keywords: api key, keys, gemini key, groq key, cost, free, price, configure, environment variables, render settings
No key is needed for detection, tracking, rules, the map, search or the built-in Ask router. A free Gemini key (GEMINI_API_KEY and GEMINI_MODEL, from Google AI Studio) adds the vision model, model-written explanations and model answers in Ask; a free Groq key is a backup. A free OpenRouter key with OPENROUTER_VISION_MODEL (for example nvidia/nemotron-3.5-super-vl:free) adds another vision model, asked first; its free tier allows about 50 looks a day unless you add credits. Set keys in the Render dashboard (or a local .env file), never in the repository. Optional settings: GEMINI_VISION_FALLBACKS, VISION_PER_MINUTE, RUN_KEEP_HOURS, and TELEGRAM_BOT_TOKEN with TELEGRAM_CHAT_ID for phone alerts.

## How do I run Vigil on my own computer or deploy it?
keywords: install, run locally, setup, deploy, render, docker, github, self host, local, requirements, command
Locally: create a Python virtual environment, pip install -r requirements-api.txt, run python scripts/build.py, build the dashboard with npm ci and npm run build in web/, then uvicorn api.main:app --port 8000 and open http://localhost:8000. To deploy free, push the repository to GitHub and create a Render Blueprint from it: render.yaml makes one Docker web service for the dashboard and the API. Add keys in the Render dashboard.

## How does tracking and memory work?
keywords: tracking, memory, identity, same car, re-identification, visits, dwell, tracker, ids, numbering
Memory matches each detection to something already seen. In footage, every frame is placed on the ground map first, so a parked car keeps its number while the drone pans; objects are matched by position, then size and colour. Visits open and close, and how long something stayed is timed in seconds. After a cut to a new view, objects are not re-identified by colour alone. In the simulated patrols, vehicles are matched by type, colour, make and model, and people only by clothing within one session.

## What does the log show?
keywords: log, agent log, events, arrived, left, scene summary, drone panned, log lines
The agent log records what happened, in video time: objects arriving and leaving (grouped when the drone moves on), what the drone did ("panned right", "switched to a new view"), people staying or running, and every ten seconds a Scene line saying what is in view and what it is doing, for example "27 vehicles (2 moving, 22 stopped or parked)". Vision model descriptions and events are logged too.

## What are the limits?
keywords: limitations, limitation, limits, weaknesses, mistakes, wrong, what it cannot do, known issues, can't do
The detectors only know their classes and the watch list's names, and from above some things look alike (a bin and a can). The watch list cannot see fire; the vision model can, but looks every few seconds and can be wrong. Positions on the map come from image motion, not GPS. A browser cannot open RTSP or RTMP streams directly. The free server keeps footage for a day and loses it on restart. Real footage has no hand-written answers, so it is not scored like the simulated patrols.

## What does the How it works page show?
keywords: how it works, architecture, diagram, pipeline, design, life of a frame, stack, technology
How it works shows the architecture as a clickable diagram (select any block to read what it does and which files hold it), the ten steps every frame goes through, the ways data comes in, and the free stack: Python and FastAPI for the agent, SQLite with full-text search for the index, React for the dashboard, ONNX Runtime in the browser for the detectors, and free Gemini and Groq models.

## Can it send alerts to my phone?
keywords: phone alerts, notifications, telegram, sms, push, notify
Yes, through Telegram. Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID on the server and high and critical alerts from live sessions and streams are sent to that chat. It is off otherwise.
