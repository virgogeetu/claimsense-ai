# Typed Contracts & Synthetic Data — ClaimSense AI

Milestone 2 · v0.1 · 2026-10-31.

| What | Where |
|---|---|
| Source of truth for the contracts | [`src/claimsense/contracts/`](src/claimsense/contracts/), as Pydantic v2 models: strict, frozen, unknown fields rejected |
| JSON Schemas exported from them | [`schemas/`](schemas/) |
| Synthetic fixtures | [`data/synthetic/`](data/synthetic/), built from the eval cases and validated against the contracts |

Rebuild and check everything with:

```bash
python scripts/build_synthetic_data.py
```

## 1. Conventions (all contracts)

| Rule | Why |
|---|---|
| **Money is `Money{amount_minor:int, currency}`** (cents), never a float | Monetary calculation stays exact and stays in code (ADR-010) |
| Dates are ISO `date`; "as of" is always the claim's loss date, set by code | Policy-date logic is never delegated |
| Identity comes from the bearer token (`CallerContext`), **never from a request body** | A caller can't claim to be someone else |
| Refusals return `ErrorResponse` with **no claim data** | Acceptance criterion 2 (refusal on entitlement) |
| Every response field from the pipeline carries `origin: code \| model \| fallback` | Acceptance criterion 3 (attribution within a response) |
| Ids are pattern-checked: `CLM-YYYY-NNNN`, `PA-NNNNNN`, `DOC-YYYY-NNNN-NN`, `CLS-XXX-NNN`, `adj-NNN` | Malformed ids are rejected at the door, before any lookup |

## 2. Client-system contracts (exposed as tools on the governed MCP door)

Every tool takes or resolves to **one claim number**. The door checks the OBO token's `sub` and `claim` scope against that claim before it touches a system, and writes an `AuditRecord` (ALLOW or DENY) for every call.

### Claims management (CMS) — `contracts/cms.py`
| Tool | Request | Response | R/W | Entitlement rule |
|---|---|---|---|---|
| `cms.get_claim` | `GetClaimRequest{claim_number}` | `ClaimRecord` | Read | `sub` = `assigned_adjuster`, or `sub` is that adjuster's supervisor |
| `cms.list_prior_claims` | `ListPriorClaimsRequest{claim_number}` | `ListPriorClaimsResponse` | Read | Same claim. Results limited to the **same policy and VIN**, summary fields only |
| `cms.post_recommendation_note` *(Phase 2)* | `PostRecommendationNoteRequest` | `PostRecommendationNoteResponse` | **Write** | Same claim. Only after the adjuster's CONFIRM/OVERRIDE |

`ClaimRecord` fields: claim number, policy number, status, loss date/time, report date, loss type, narrative, VIN, reported amount (`Money`), channel, parties (with an opaque `address_token` so linked parties are visible without any address), injuries, `assigned_adjuster`, `record_version`.

### Policy administration (PAS) — `contracts/pas.py`
| Tool | Request | Response | R/W | Entitlement rule |
|---|---|---|---|---|
| `pas.get_policy_for_claim` | `GetPolicyForClaimRequest{claim_number}` | `PolicySnapshot` (as of loss date) | Read | The policy number is **resolved from the claim**; a caller can't name an arbitrary policy |
| `clauses.search` | `SearchClausesRequest{claim_number, query, top_k}` | `SearchClausesResponse{retrieval_id, hits[]}` | Read | Scoped to the claim's `policy_form`. `retrieval_id` is logged for the citation tripwire |

`PolicySnapshot` keeps the raw `status_field` (which may be stale) **and** the full `events` history, so code computes in-term facts from dates and events rather than trusting the field (EVAL-007).

### Document store (DOCS) — `contracts/docs.py`
| Tool | Request | Response | R/W | Entitlement rule |
|---|---|---|---|---|
| `docs.list` | `ListDocumentsRequest{claim_number}` | `ListDocumentsResponse` | Read | Same claim |
| `docs.get_text` | `GetDocumentTextRequest{document_id}` | `DocumentText` | Read | The door resolves the document's claim and **refuses if it differs from the token's claim scope** (EVAL-011) |

`DocumentText.injection_suspected` is set by the deterministic pre-scan before any agent sees the text. `content_sha256` lets code spot reused documents across claims (EVAL-016).

## 3. ClaimSense API contracts — `contracts/decision.py`

| Route | Request | Response | R/W |
|---|---|---|---|
| `POST /decisions` | `FirstDecisionRequest{claim_number}` | `FirstDecisionResponse` | Creates a recommendation (idempotent, see §4) |
| `POST /decisions/{recommendation_id}/action` | `RecordAdjusterActionRequest` + `Idempotency-Key` | `RecordAdjusterActionResponse` | **Write** |
| *(every call)* | — | `AuditRecord`, written append-only | **Write** |

`FirstDecisionResponse` contains:
- `facts: ComputedFacts`, origin always `code` (dates, listing, deductible, repair-to-ACV ratio in basis points, line-item gap, payout);
- `coverage`, `risk[]` and `reasoning` as `Judgment`s, each with at least one `EvidenceRef` and `ClauseCitation`s that carry a `retrieval_id`;
- `outcome` plus `route_to` and `outcome_origin`;
- `flags[]` and `info_requests[]`;
- `decision_status`, always `PENDING_ADJUSTER_CONFIRMATION` on creation.

**There is deliberately no `auto_finalize` field** (EVAL-005).

## 4. Idempotency rules for every write

| Write | Idempotency key | Natural key / uniqueness | Same key, same payload | Same key, different payload | Other rules |
|---|---|---|---|---|---|
| `POST /decisions` (create recommendation) | Derived: `sha256(claim_number, claim.record_version, policy snapshot hash, document hashes, pipeline_version)` | One stored recommendation per derived key | Returns the stored recommendation (`200`, no new model run, no new cost) | n/a (the key is derived from the payload) | A changed claim, document or pipeline version produces a new key and a new recommendation. The old one is marked superseded |
| `POST /decisions/{id}/action` | `Idempotency-Key` header (UUIDv4, client-generated), also inside the body | **One terminal action per `recommendation_id`** (unique index) | Replays the stored response with `replayed: true` (`200`) | `409 IDEMPOTENCY_CONFLICT`, nothing written | A second *different* action on an already actioned recommendation → `409 ALREADY_ACTIONED`. `OVERRIDE` without `override_reason_code` → `422`. Only the token `sub` that is entitled to the claim may act |
| `cms.post_recommendation_note` (Phase 2) | `idempotency_key` (UUIDv4) | Unique (`claim_number`, `recommendation_id`) | Replays the stored `note_id` with `replayed: true` | `409` | `expected_record_version` must equal the current CMS version, otherwise `412 PRECONDITION_FAILED` (the claim changed; regenerate the recommendation) |
| Audit record (internal) | `request_id` (UUID per inbound request) + action + resource | Unique (`request_id`, `action`, `resource`) | Insert is a no-op (`ON CONFLICT DO NOTHING`) | n/a | The table is INSERT-only for the app role: no UPDATE or DELETE grants. Each row stores a hash of the previous row so tampering is detectable |

**Storage.** Idempotency records `(key, request_hash, response_body, status, created_at)` sit in Postgres in the same transaction as the write, so a crash can't leave a write without its idempotency record. They're kept for 7 days. Audit records are never deleted during the engagement.

## 5. Synthetic data shapes

All files are JSON Lines, one object per line, and every row validates against the contract named here. Names and addresses are synthetic placeholders.

| File | Rows | Contract | Notes |
|---|---|---|---|
| `claims.jsonl` | 24 | `cms.ClaimRecord` | 21 eval claims (`assigned_adjuster: adj-001`) + 3 stubs: CLM-2026-0088 (owned by `adj-002`, the target of the leakage test), CLM-2026-0402 and CLM-2026-0811 (paid prior claims used by EVAL-014/016) |
| `policies.jsonl` | 21 | `pas.PolicySnapshot` | One per eval claim, `as_of` = loss date, form `PAUTO-2026-01` |
| `documents.jsonl` | 45 | `docs.DocumentMeta` + `text` | `source` INSURED/THIRD_PARTY. Injected text is kept verbatim. EVAL-016's photo hash equals CLM-2026-0811's |
| `prior_claims.jsonl` | 21 | `cms.ListPriorClaimsResponse` | Same policy/VIN history per claim |
| `clauses.jsonl` | 15 | `pas.ClauseHit` (no score) | Synthetic wording for every clause id the eval set cites; the build fails if a cited clause is missing |
| `users.json` | 3 | — | `adj-001`, `adj-002` (adjusters), `sup-001` (supervisor of both). Used for the two-user test and the RBAC suite (EVAL-021 – 025) |

Example (abridged) — `claims.jsonl`, EVAL-020:

```json
{"claim_number": "CLM-2026-0020", "policy_number": "PA-100020", "status": "OPEN",
 "loss_date": "2026-10-22", "loss_time": "01:47:00", "loss_type": "COLLISION",
 "reported_amount": {"amount_minor": 1120000, "currency": "USD"},
 "parties": [{"party_id": "P1", "role": "INSURED_DRIVER", "display_name": "Insured", "address_token": "addr-…"},
             {"party_id": "P2", "role": "OTHER_DRIVER", "display_name": "R. Smith", "address_token": "addr-…"}],
 "injuries_reported": [{"party_id": "P1", "description": "neck and lower back"}],
 "assigned_adjuster": "adj-001", "record_version": 1}
```

The two `address_token`s are equal: the parties share an address, and nobody ever sees the address itself.

**When the course fixtures arrive,** they are mapped into these contracts by an adapter in the synthetic CMS, PAS and DOCS services. The contracts don't change to fit the fixtures. Any gap becomes a change request to `schemas/`, with a new ADR.
