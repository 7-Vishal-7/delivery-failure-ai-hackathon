# Demo requirements traceability

| Requirement | Demo implementation | Automated evidence |
|---|---|---|
| FR-01–03 | Case creation, structured edits, eight reasons and unique case IDs | Form validation, unique IDs, stale-edit checks, field audit and fixture import |
| FR-04–05 | Five checklist items, six exception rules, acknowledgement and reattempt gate | Partial checklist rejection, damage blocker acknowledgement and resolution |
| FR-06 | Follow-up task assignment, due date, overdue display and completion note | Task completion requires a note |
| FR-07–09 | Editable case summary, customer message and recipient-specific internal note | Draft privacy, explicit save, model success and fallback, Streamlit draft flow |
| FR-10 | Reattempt scheduling, cancellation, completion, return and closure | Transition restrictions, cancellation, reattempt limit and read-only closure |
| FR-11 | Role-scoped append-only audit with action, date, and keyword filters | Field-change evidence, transactional updates, audit update/delete rejection |
| FR-12 | Five assistance actions, offline templates and optional local rewriting | Mocked model transport and offline fallback |
| NFR-01–06 | Loopback demo with persistent data, stale-edit protection and labeled controls | Functional and smoke checks. Enterprise identity, encryption, load targets, and formal accessibility validation remain open. |

The module specifications and FRD use different requirement numbering in places. This matrix uses the FRD numbering.
