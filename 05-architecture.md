# Solution Architecture — ClaimSense AI

Milestone 2 · v0.1 · 2026-10-31 · Related: [SoW](04-statement-of-work.md) · [Contracts & data](08-contracts-and-data.md) · [Risk register](07-risk-register.md) · [DECISIONS.md](DECISIONS.md)

## 1. Building blocks, one per problem from discovery

| Problem (from the charter) | Building block |
|---|---|
| Evidence is scattered across CMS, PAS and DOCS; the adjuster is the integration layer | One **governed MCP door** that all reads go through, with typed tools per system |
| Coverage depends on clause wording, not a status field | **Coverage Check agent** with retrieval over the **policy clause corpus**; it cites clause ids |
| Fraud is a score threshold, not a reading of the file | **Document Intake** and **Claim Assessment** agents that read the whole file and cite evidence |
| Identity, dates and money must never be delegated to a model | A **deterministic spine** in code: auth, entitlement, date and money facts, outcome precedence |
| A licensed adjuster is accountable for every outcome | An **adjuster UI** where every outcome is confirmed or overridden; nothing is final until then |
| Act as the right adjuster, fully audited | **On-behalf-of (OBO) token** plus RBAC in the MCP door, and an append-only **audit log** |
| "Prove it" before it ships | An **evaluation gate in CI** that blocks the image push |

## 2. Reference architecture

Legend: **blue = deterministic code** · **orange = model judgment** · **green = human** · **grey = client systems of record (synthetic)**. Every arrow is a numbered data flow, described in §3.

```mermaid
flowchart LR
  subgraph HUMAN["HUMAN"]
    ADJ["Licensed adjuster<br/>browser"]
  end

  subgraph CODE["DETERMINISTIC CODE — identity · access · dates · money"]
    UI["Adjuster UI<br/>S3 + CloudFront"]
    IDP["Amazon Cognito<br/>user pool (OIDC)"]
    API["ClaimSense API (FastAPI, ECS Fargate)<br/>authN · entitlement check · idempotency<br/>orchestrator · computed facts · precedence"]
    MCP["Governed MCP door (ECS Fargate)<br/>OBO token check · RBAC per tool<br/>injection pre-scan · audit every call"]
    DB[("RDS PostgreSQL<br/>recommendations · actions<br/>idempotency keys · audit (append-only)<br/>clause index (pgvector)")]
    OBS["CloudWatch<br/>logs · traces · dashboard · alarm"]
  end

  subgraph MODEL["MODEL JUDGMENT — OpenAI Agents SDK, strict typed outputs, always cited"]
    RD["Document Intake agent"]
    CV["Coverage Check agent"]
    RK["Claim Assessment agent"]
    DR["Decision Draft agent"]
  end

  subgraph SOR["CLIENT SYSTEMS OF RECORD (synthetic fixtures)"]
    CMS["Claims management (CMS)"]
    PAS["Policy administration (PAS)"]
    DOCS["Document store (DOCS)<br/>S3"]
  end

  OAI["OpenAI API<br/>(subprocessor)"]

  ADJ -- "F1 sign-in → ID/access token (JWT)" --> IDP
  ADJ -- "F2 HTTPS: UI assets" --> UI
  UI -- "F3 POST /decisions {claim_number} + bearer JWT" --> API
  API -- "F4 entitlement check in code (assigned_adjuster / team) → allow or refuse + audit" --> DB
  API -- "F5 MCP calls with OBO token (sub=adjuster, act=orchestrator, claim scope, 5-min TTL)" --> MCP
  MCP -- "F6 cms.get_claim · cms.list_prior_claims" --> CMS
  MCP -- "F7 pas.get_policy_for_claim (as of loss date)" --> PAS
  MCP -- "F8 docs.list · docs.get_text (+ injection pre-scan)" --> DOCS
  MCP -- "F9 audit record per tool call (ALLOW/DENY)" --> DB
  API -- "F10 computed facts (code) + file as delimited data" --> RD
  RD -- "F11 typed facts & contradictions, each with source ref" --> CV
  CV -- "F12 clauses.search via MCP (same OBO token) → clause ids + retrieval_id" --> MCP
  MCP -- "F13 vector + full-text search over clause corpus" --> DB
  CV -- "F14 coverage judgment + clause citations" --> RK
  RK -- "F15 fraud / total-loss / injury indicators + evidence" --> DR
  DR -- "F16 draft outcome, reasoning, citations (origin=model)" --> API
  RD & CV & RK & DR -.->|"F17 prompts + data in, typed JSON out (HTTPS, API key from Secrets Manager)"| OAI
  API -- "F18 citation tripwire + precedence + store recommendation" --> DB
  API -- "F19 FirstDecisionResponse (status PENDING_ADJUSTER_CONFIRMATION)" --> UI
  UI -- "F20 POST /decisions/{id}/action CONFIRM|OVERRIDE + Idempotency-Key" --> API
  API -- "F21 action + audit record" --> DB
  API & MCP -- "F22 OTel traces, metrics, structured logs" --> OBS

  classDef code fill:#dbeafe,stroke:#1d4ed8,color:#0b1f4d
  classDef model fill:#ffedd5,stroke:#c2410c,color:#4a1d06
  classDef human fill:#dcfce7,stroke:#15803d,color:#0b3d1c
  classDef sor fill:#f3f4f6,stroke:#4b5563,color:#111827
  class UI,IDP,API,MCP,DB,OBS code
  class RD,CV,RK,DR model
  class ADJ human
  class CMS,PAS,DOCS,OAI sor
```

**The boundary rule.**
- No blue box asks a model what to do, and no orange box touches identity, access, dates, money or a system of record.
- Agents never call CMS, PAS or DOCS. The orchestrator fetches the file through the MCP door under the adjuster's OBO identity and passes it to the agents as data.
- The only tool any agent holds is `clauses.search`, and that call also goes through the door under the same OBO token.

## 3. Data flows

| # | From → To | Data | Transport / auth | Side | Audited |
|---|---|---|---|---|---|
| F1 | Adjuster → Cognito | Credentials → ID/access JWT | OIDC (PKCE) over TLS | Code | Cognito logs |
| F2 | Adjuster → UI | Static assets | HTTPS / CloudFront | Code | — |
| F3 | UI → API | `FirstDecisionRequest {claim_number}` | HTTPS, bearer JWT verified (sig, exp, aud) | Code | Yes |
| F4 | API → DB | Entitlement lookup (claim's `assigned_adjuster`, supervisor team); refusal returns `ErrorResponse NOT_ENTITLED` with no claim data | In-VPC TLS | **Code, before any agent** | Yes (ALLOW/DENY) |
| F5 | API → MCP | Tool calls with an OBO token minted by the API: `sub`=adjuster, `act`=orchestrator, `claim`=claim_number, TTL 5 min, KMS-signed | MCP streamable HTTP over TLS | Code | Yes |
| F6 | MCP → CMS | `ClaimRecord`, `ListPriorClaimsResponse` (same policy and VIN only) | Adapter over synthetic tables | Code | Yes |
| F7 | MCP → PAS | `PolicySnapshot` as of the loss date; the policy number comes from the claim, never from the caller | Adapter | Code | Yes |
| F8 | MCP → DOCS | `ListDocumentsResponse`, `DocumentText` with `injection_suspected` set by the deterministic pre-scan | S3 GetObject via adapter | Code | Yes, per document id |
| F9 | MCP → DB | `AuditRecord` per tool call | In-VPC | Code | — |
| F10 | API → Document Intake | `ComputedFacts` (code) + claim, policy and documents as delimited, provenance-labelled data | In process (Agents SDK) | Code → Model | Trace |
| F11 | Document Intake → Coverage Check | Extracted facts and contradictions, each with an `EvidenceRef` | Typed handoff (Pydantic) | Model | Trace |
| F12 | Coverage Check → MCP | `SearchClausesRequest` scoped to the claim's policy form | MCP, same OBO token | Model → Code | Yes |
| F13 | MCP → DB | pgvector + full-text query; `retrieval_id` logged | In-VPC | Code | Yes |
| F14 | Coverage Check → Claim Assessment | Coverage `Judgment` with `ClauseCitation[]` | Typed handoff | Model | Trace |
| F15 | Claim Assessment → Decision Draft | Assessment `Judgment[]` (fraud, total loss, injury) with evidence | Typed handoff | Model | Trace |
| F16 | Decision Draft → API | Draft outcome, `route_to`, reasoning, info requests | Typed output | Model → Code | Trace |
| F17 | Agents ↔ OpenAI | Prompts with synthetic data; typed JSON responses | HTTPS; key in Secrets Manager | Model | Token and cost metrics |
| F18 | API → DB | **Citation tripwire**: every cited clause id must be in a logged `retrieval_id`, otherwise the outcome becomes `FLAG`. Then the code precedence check, then the stored `FirstDecisionResponse` | In-VPC | **Code** | Yes |
| F19 | API → UI | `FirstDecisionResponse`, every field tagged `origin: code/model/fallback` | HTTPS | Code | Yes |
| F20 | UI → API | `RecordAdjusterActionRequest` + `Idempotency-Key` | HTTPS, JWT | Human → Code | Yes |
| F21 | API → DB | Terminal action, idempotency record, audit | In-VPC | Code | Yes |
| F22 | API, MCP → CloudWatch | Traces, p95 latency, error rate, call volume, token cost | OTel / CloudWatch agent | Code | — |

## 4. Where the code/model line falls, and why

| Concern | Lives in | Why not the other side |
|---|---|---|
| Who the caller is; whether they may see this claim | Code (API F4, MCP door F5–F8) | An instruction to a model can be talked around. RBAC as a prompt grades as Weak |
| Loss inside the term, days since inception, cancellation before loss | Code → `ComputedFacts` | Date arithmetic must be exact. The stale-status trap (EVAL-007) is caught by computing from dates, not by reading the field |
| Deductible, repair-to-ACV ratio, line-item sums, payout | Code, integer minor units | Money is never delegated (brief constraint 1) |
| Does the policy respond, by which clause? | Model (Coverage Check), citing retrieved clause ids | Depends on clause wording, which a rule table can't read |
| Is the narrative consistent? Fraud, total-loss or injury exposure? | Model (Document Intake, Claim Assessment), citing evidence | Depends on consistency across documents |
| Final outcome precedence; refusing an uncited verdict | Code (F18) | Keeps the model's verdict auditable and overridable |
| When the model is unavailable | Code fallback, tagged `origin: fallback`, with outcome forced to `FLAG` | The slides require model and fallback output to be distinguishable |
| Final decision | Human (F20) | Brief: a licensed adjuster confirms every outcome |

## 5. Runtime sequence (one claim)

```mermaid
sequenceDiagram
  autonumber
  actor A as Adjuster
  participant API as API (code)
  participant M as MCP door (code)
  participant AG as Agents (model)
  participant DB as Postgres
  A->>API: POST /decisions {claim} + JWT
  API->>DB: entitlement check (code)
  alt not entitled
    API->>DB: audit DENY
    API-->>A: 403 NOT_ENTITLED (no claim data)
  else entitled
    API->>M: get claim / policy / docs (OBO token)
    M->>DB: audit ALLOW per call
    API->>API: compute facts (dates, money)
    API->>AG: Document Intake → Coverage Check (clauses.search via M) → Claim Assessment → Decision Draft
    AG-->>API: typed draft + citations
    API->>API: citation tripwire, precedence (code)
    API->>DB: store recommendation + audit
    API-->>A: recommendation (PENDING_ADJUSTER_CONFIRMATION)
    A->>API: CONFIRM / OVERRIDE + Idempotency-Key
    API->>DB: action + audit
  end
```

## 6. Deployment on AWS (one account, one region)

| Component | AWS service | Notes |
|---|---|---|
| UI | S3 + CloudFront | Static SPA; the framework is our choice |
| Identity | Cognito user pool | Synthetic users `adj-001`, `adj-002`, `sup-001` |
| API, MCP door, synthetic CMS/PAS/DOCS adapters | ECS Fargate services behind an ALB (HTTPS) | One container image per service, built in CI |
| Data | RDS PostgreSQL with pgvector | Encrypted with KMS. The audit table is INSERT-only for the app role |
| Documents | S3 bucket, SSE-KMS, block public access | Synthetic files only |
| Secrets | Secrets Manager (OpenAI key), KMS (OBO signing key) | No secrets in the repo or in prompts |
| Images | ECR | Pushed **only** if the eval gate passes |
| CI/CD | GitHub Actions with OIDC to AWS (no long-lived keys) | lint → unit → contracts → **eval gate** → build → push → deploy |
| Observability | CloudWatch logs, metrics, dashboard | Error rate, call volume, p95 latency. Alarm: p95 > 120 s or 5xx > 2% over 5 min |

**Integration topology.** Point-to-point through the one MCP door. There are three systems and the traffic is request/reply, so an iPaaS hub or an event mesh would be overkill for a five-week pilot. We revisit this if intake becomes event-driven.

## 7. Stack-choice matrix

The brief fixes the platform as OpenAI Agents SDK on AWS. The matrix records when that answer would flip.

| Dimension | **OpenAI Agents SDK + AWS (ours)** | Azure + AI Foundry | Google ADK + Gemini |
|---|---|---|---|
| Client cloud | AWS (assumed; the cohort standard) | Microsoft / Entra-first | GCP / Workspace-first |
| Identity | Cognito / IAM Identity Center + our OBO token | Entra Agent ID (native OBO) | Workspace IAM |
| Retrieval | pgvector in RDS (ADR-008) | Azure AI Search | Vertex AI Search |
| Typed output | Agents SDK `output_type` (Pydantic, strict) | Structured outputs | Gemini response schema |
| When it flips | — | The client is M365/Entra-first | The client is GCP-first or very cost-sensitive |

| Component choice | Picked | Rejected (why) |
|---|---|---|
| Compute | ECS Fargate | Lambda (cold starts plus the 15-min ceiling don't suit a multi-agent run; awkward for an MCP server). EKS (operational weight is too much for five weeks) |
| Clause retrieval | Postgres + pgvector + full-text | Bedrock Knowledge Base or OpenAI vector store (clause ids and `retrieval_id` logging are harder to control). OpenSearch (cost and operations for 15–500 clauses) |
| Access layer | Custom MCP server | Agents calling REST directly (no single place to enforce and audit). API Gateway alone (no tool-level RBAC or pre-scan) |
