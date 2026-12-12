CREATE TABLE IF NOT EXISTS cases (
    case_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    details TEXT NOT NULL CHECK (json_valid(details)),
    status TEXT NOT NULL DEFAULT 'New',
    checklist TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(checklist)),
    acknowledged TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(acknowledged)),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    revision INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY,
    case_id TEXT NOT NULL REFERENCES cases(case_id),
    description TEXT NOT NULL,
    priority TEXT NOT NULL,
    owner TEXT NOT NULL,
    due TEXT NOT NULL,
    action TEXT NOT NULL,
    resolution TEXT
);
CREATE TABLE IF NOT EXISTS reattempts (
    id INTEGER PRIMARY KEY,
    case_id TEXT NOT NULL REFERENCES cases(case_id),
    owner TEXT NOT NULL,
    due TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('scheduled', 'completed', 'cancelled'))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_scheduled_reattempt
    ON reattempts(case_id) WHERE status = 'scheduled';
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY,
    case_id TEXT NOT NULL REFERENCES cases(case_id),
    occurred_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    actor TEXT NOT NULL,
    role TEXT NOT NULL,
    event TEXT NOT NULL,
    detail TEXT NOT NULL CHECK (json_valid(detail))
);
CREATE INDEX IF NOT EXISTS case_audit ON audit(case_id, id);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
BEGIN
    SELECT RAISE(ABORT, 'Audit entries are append-only');
END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
BEGIN
    SELECT RAISE(ABORT, 'Audit entries are append-only');
END;
CREATE TRIGGER IF NOT EXISTS audit_no_replace BEFORE INSERT ON audit
WHEN EXISTS (SELECT 1 FROM audit WHERE id = NEW.id)
BEGIN
    SELECT RAISE(ABORT, 'Audit entries are append-only');
END;
