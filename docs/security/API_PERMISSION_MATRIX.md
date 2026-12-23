# API role-to-endpoint permission matrix

Generated from `tests/test_api_permission_matrix.py`, which runs every row for every demo role.
A cell is **Allowed** when the role passes authorization, and **Denied** when it receives 403.
Anonymous callers receive 401 on every protected operation. Public endpoints are listed separately.

| Method | Path | Admin | Auditor | Maker | Checker | Viewer |
|---|---|---|---|---|---|---|
| GET | `/api/v1/me` | Allowed | Allowed | Allowed | Allowed | Allowed |
| GET | `/api/v1/loans` | Allowed | Allowed | Allowed | Allowed | Allowed |
| GET | `/api/v1/loans/NOPE-404` | Allowed | Allowed | Allowed | Allowed | Allowed |
| GET | `/api/v1/jobs/NOPE-404` | Allowed | Allowed | Allowed | Allowed | Allowed |
| GET | `/api/v1/findings` | Allowed | Allowed | Allowed | Allowed | Allowed |
| GET | `/api/v1/findings/NOPE-404` | Allowed | Allowed | Allowed | Allowed | Allowed |
| GET | `/api/v1/findings/NOPE-404/history` | Allowed | Allowed | Allowed | Allowed | Allowed |
| GET | `/api/v1/findings/NOPE-404/integrity` | Allowed | Allowed | Allowed | Allowed | Allowed |
| GET | `/api/v1/workflow/tasks/queue` | Allowed | Allowed | Allowed | Allowed | Allowed |
| POST | `/api/v1/loans/NOPE-404/documents` | Allowed | Denied | Allowed | Denied | Denied |
| POST | `/api/v1/findings` | Allowed | Allowed | Denied | Allowed | Denied |
| POST | `/api/v1/findings/NOPE-404/triage` | Allowed | Allowed | Denied | Allowed | Denied |
| POST | `/api/v1/findings/NOPE-404/evidence` | Allowed | Allowed | Denied | Allowed | Denied |
| POST | `/api/v1/findings/NOPE-404/supersede` | Allowed | Allowed | Denied | Allowed | Denied |
| POST | `/api/v1/findings/NOPE-404/responses` | Allowed | Denied | Allowed | Denied | Denied |
| POST | `/api/v1/findings/NOPE-404/resubmit` | Allowed | Allowed | Denied | Allowed | Denied |
| POST | `/api/v1/findings/NOPE-404/review` | Allowed | Allowed | Denied | Allowed | Denied |
| POST | `/api/v1/workflow/tasks` | Denied | Denied | Denied | Denied | Denied |
| POST | `/api/v1/workflow/tasks/NOPE-404/reassign` | Allowed | Allowed | Denied | Allowed | Denied |
| POST | `/api/v1/workflow/tasks/NOPE-404/escalate` | Allowed | Allowed | Denied | Allowed | Denied |
| POST | `/api/v1/workflow/tasks/NOPE-404/close` | Allowed | Allowed | Denied | Allowed | Denied |

## Public endpoints (no authentication, by design)

- `POST /api/v1/auth/demo-login`: demo sign-in (returns 404 outside development; see `src/api/main.py`).
- `GET /health`, `GET /health/live`, `GET /health/ready`, `GET /ready`: liveness and readiness. They report status only.

## Notes

- Admin on `POST /api/v1/workflow/tasks` is refused by scope for an unknown case, not by role.
- Makers are denied resubmission, evidence and triage because those belong to the finding's creator or to reviewers.
- Permission is checked before a record is looked up for evidence, so a denied caller cannot learn whether an id exists.
