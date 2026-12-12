# Demo architecture

```mermaid
flowchart LR
    Data["Customer, order and failure CSVs"] --> Import["Fixture loader and synthetic substitutions"]
    Import --> DB[("SQLite")]
    User["Operations user"] --> UI["Streamlit dashboard and forms"]
    UI --> Rules["Python case workflow and role rules"]
    Rules --> DB
    UI --> Draft["Editable drafts"]
    Rules --> Draft
    Draft -. "Optional loopback rewrite" .-> Model["Local Ollama"]
    Draft --> Review["Human review and explicit save"]
    Review --> Rules
```

SQLite stores cases, tasks, reattempts, and audit events. Case fields form a validated JSON payload. Foreign keys link related records, a partial unique index allows one scheduled reattempt per case, and triggers reject audit updates and deletes. Workflow changes and their audit records are committed in the same transaction. Case revisions reject competing stale edits.

The dashboard uses per-role case visibility and routes writes through backend role checks. Its three selectable identities are demo users. The default data and test paths use synthetic records. The UI binds to loopback, and the optional model connection targets the same machine.
