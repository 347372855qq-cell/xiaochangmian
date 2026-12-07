CREATE TABLE IF NOT EXISTS telemetry_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  install_id TEXT NOT NULL,
  version TEXT NOT NULL,
  os TEXT,
  name TEXT NOT NULL,
  props TEXT,
  created_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_telemetry_created ON telemetry_events(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_telemetry_name ON telemetry_events(name);

CREATE UNIQUE INDEX IF NOT EXISTS idx_telemetry_event_unique ON telemetry_events(install_id, name, created_at);
