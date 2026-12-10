# Vigil console

React + Vite dashboard for Vigil. See the main [README](../README.md) for the whole project.

```bash
npm ci
npm run dev     # proxies /api to http://localhost:8000 (run uvicorn api.main:app there)
npm run build   # writes dist/, which the FastAPI server serves
npm run lint    # oxlint
```

- `src/pages/console/`: the console views (Live video, Replay, Alerts, Visitors, Frame index, Ask, Rules, Evaluation, Settings, Report).
- `src/lib/`: data loading (`data.jsx`), the live analysis loop (`liveEngine.js`), YOLOv8 in the browser (`yoloDetector.js`),
  drone-motion estimate (`motion.js`), live box tracing for replay (`liveTrace.js`), clip storage in IndexedDB (`videoStore.js`).
- `public/models/`: the two ONNX detectors (drone-trained YOLOv8n and the 80-class YOLOv8n). `public/data/`: saved runs, written by `scripts/build.py`.
