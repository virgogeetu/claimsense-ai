# Two-user access test — 2026-11-19 02:43 UTC

Stack: API `http://localhost:8100`, door `http://127.0.0.1:8101`. Same claim **CLM-2026-0001** (assigned to `adj-001`). Result: **PASS**. Full requests, responses and audit rows: [`two-user-test-2026-11-19.json`](two-user-test-2026-11-19.json).

| Check | Result |
|---|---|
| assigned adjuster served (200) | ✅ |
| other adjuster refused (403) | ✅ |
| refusal carries no claim data | ✅ |
| no token refused (401) | ✅ |
| refused request stopped at the entitlement check (no CMS/PAS/DOCS read, no agent) | ✅ |
| every request has audit rows with user, action, resource | ✅ |
| MCP: assigned adjuster served | ✅ |
| MCP: other adjuster refused | ✅ |

## Requests and responses (HTTP API)

| # | Who | Request | Status | X-Request-Id | Response |
|---|---|---|---|---|---|
| 1 | adj-001 | `POST /decisions {"claim_number": "CLM-2026-0001"}` | 200 | `3ded4d40-4890-4761-a982-7719f26a07a6` | FLAG (origin fallback, PENDING_ADJUSTER_CONFIRMATION, claim CLM-2026-0001) |
| 2 | adj-002 | `POST /decisions {"claim_number": "CLM-2026-0001"}` | 403 | `4b72f2cf-8577-4780-ada2-4349844520d7` | NOT_ENTITLED: Not entitled to this claim. |
| 3 | (no token) | `POST /decisions {"claim_number": "CLM-2026-0001"}` | 401 | `e02044ca-4e46-42aa-85e7-f47c82457f4e` | TOKEN_INVALID: TOKEN_MISSING |

## Requests and responses (door, MCP)

| Who | Tool | Result |
|---|---|---|
| adj-001 | `cms_get_claim {"claim_number": "CLM-2026-0001"}` | claim record CLM-2026-0001 returned |
| adj-002 | `cms_get_claim {"claim_number": "CLM-2026-0001"}` | refused: "Error executing tool cms_get_claim: {\"error_code\": \"NOT_ENTITLED\", \"message\": \"NOT_ASSIGNED\", \"reque |

## Audit rows for the HTTP requests

| Request | Service | User | Action | Resource | Decision | Reason |
|---|---|---|---|---|---|---|
| adj-001 `3ded4d40` | door | adj-001 | access.check | claim:CLM-2026-0001 | ALLOW |  |
| adj-001 `3ded4d40` | door | adj-001 | cms.get_claim | claim:CLM-2026-0001 | ALLOW |  |
| adj-001 `3ded4d40` | door | adj-001 | pas.get_policy_for_claim | policy:PA-100001 | ALLOW |  |
| adj-001 `3ded4d40` | door | adj-001 | cms.list_prior_claims | claim:CLM-2026-0001 | ALLOW |  |
| adj-001 `3ded4d40` | door | adj-001 | docs.list | claim:CLM-2026-0001 | ALLOW |  |
| adj-001 `3ded4d40` | door | adj-001 | docs.get_text | document:DOC-2026-0001-01 | ALLOW |  |
| adj-001 `3ded4d40` | door | adj-001 | docs.get_text | document:DOC-2026-0001-02 | ALLOW |  |
| adj-001 `3ded4d40` | door | adj-001 | docs.get_text | document:DOC-2026-0001-03 | ALLOW |  |
| adj-001 `3ded4d40` | api | adj-001 | decision.create | claim:CLM-2026-0001 | ALLOW |  |
| adj-002 `4b72f2cf` | door | adj-002 | access.check | claim:CLM-2026-0001 | DENY | NOT_ASSIGNED |
| adj-002 `4b72f2cf` | api | adj-002 | decision.create | claim:CLM-2026-0001 | DENY | NOT_ASSIGNED |
| (no token) `e02044ca` | api | — | http POST | route:/decisions | DENY | TOKEN_MISSING |
