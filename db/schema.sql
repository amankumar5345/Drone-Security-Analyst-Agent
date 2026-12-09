-- Vigil frame index. One SQLite file; every row is tagged with run_id.
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY, scenario_id TEXT, mode TEXT, title TEXT, started_at TEXT,
  stats_json TEXT, config_json TEXT
);
CREATE TABLE IF NOT EXISTS frames (
  frame_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, scenario_id TEXT, seq INTEGER, ts TEXT,
  zone TEXT, lat REAL, lon REAL, alt_m REAL, battery_pct REAL, drone_state TEXT,
  telemetry_ok INTEGER, description TEXT, caption TEXT, source TEXT, image_url TEXT, perception TEXT
);
CREATE TABLE IF NOT EXISTS detections (
  det_id INTEGER PRIMARY KEY AUTOINCREMENT, frame_id TEXT NOT NULL REFERENCES frames(frame_id),
  run_id TEXT, obj_class TEXT, subtype TEXT, color TEXT, make TEXT, model TEXT, attributes TEXT,
  zone TEXT, action TEXT, confidence REAL, entity_id TEXT, source TEXT, bbox TEXT
);
CREATE TABLE IF NOT EXISTS entities (
  entity_id TEXT PRIMARY KEY, run_id TEXT, obj_class TEXT, label TEXT, signature_json TEXT,
  first_seen TEXT, last_seen TEXT, visit_count INTEGER, known INTEGER, known_label TEXT,
  status TEXT, current_zone TEXT
);
CREATE TABLE IF NOT EXISTS visits (
  visit_id TEXT PRIMARY KEY, entity_id TEXT REFERENCES entities(entity_id), run_id TEXT,
  start_ts TEXT, end_ts TEXT, zones_json TEXT, frame_ids_json TEXT
);
CREATE TABLE IF NOT EXISTS events (
  event_id TEXT PRIMARY KEY, run_id TEXT, ts TEXT, kind TEXT, entity_id TEXT, zone TEXT,
  frame_id TEXT, log_text TEXT, data_json TEXT
);
CREATE TABLE IF NOT EXISTS alerts (
  alert_id TEXT PRIMARY KEY, run_id TEXT, rule_id TEXT, category TEXT, severity TEXT, status TEXT,
  first_ts TEXT, last_ts TEXT, count INTEGER, entity_id TEXT, zone TEXT, text TEXT,
  evidence_json TEXT, rationale TEXT, recommendation TEXT, enriched_by TEXT, response_json TEXT
);
CREATE TABLE IF NOT EXISTS summaries (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, scope TEXT, from_ts TEXT, to_ts TEXT, text TEXT
);

CREATE INDEX IF NOT EXISTS ix_frames_run_ts ON frames(run_id, ts);
CREATE INDEX IF NOT EXISTS ix_det_run_class ON detections(run_id, obj_class, subtype);
CREATE INDEX IF NOT EXISTS ix_det_entity ON detections(entity_id);
CREATE INDEX IF NOT EXISTS ix_det_frame ON detections(frame_id);
CREATE INDEX IF NOT EXISTS ix_events_run ON events(run_id, kind, ts);
CREATE INDEX IF NOT EXISTS ix_alerts_run ON alerts(run_id, severity, status);

CREATE VIRTUAL TABLE IF NOT EXISTS frames_fts USING fts5(
  description, caption, content='frames', content_rowid='rowid'
);
CREATE TRIGGER IF NOT EXISTS frames_ai AFTER INSERT ON frames BEGIN
  INSERT INTO frames_fts(rowid, description, caption) VALUES (new.rowid, new.description, new.caption);
END;
CREATE TRIGGER IF NOT EXISTS frames_ad AFTER DELETE ON frames BEGIN
  INSERT INTO frames_fts(frames_fts, rowid, description, caption) VALUES ('delete', old.rowid, old.description, old.caption);
END;
