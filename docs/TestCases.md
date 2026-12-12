# Demo test cases

Run the workflow and UI checks with `python -m unittest discover -s tests -v`.

| Scenario | Expected result |
|---|---|
| Import the sample case set twice | Ten distinct cases with linked orders and synthetic contacts |
| Submit an incomplete case | Required-field feedback and no case creation |
| Edit an existing case with an older revision | Rejected write and preserved current values |
| Access an unassigned case as Support | Denied by the backend |
| Schedule with partial checks or an acknowledged damage blocker | No scheduled reattempt |
| Complete two reattempts, return the case and close it | Limit enforced, valid return, closed case becomes read-only |
| Complete a task without a resolution note | Rejected, task stays open |
| Draft and save an edited message | Customer draft excludes internal fields. Audit gains records only after explicit save. |
| Simulate a model response and a timeout | Model text is labeled and timeout returns a template |
