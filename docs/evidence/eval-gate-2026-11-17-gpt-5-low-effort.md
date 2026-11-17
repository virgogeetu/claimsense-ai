# Eval report — 2026-11-17T17:36:05Z

Runner: **openai** · model: `gpt-5[effort:intake=low,coverage=low,assessment=low,draft=minimal]` · gate: **FAIL**

Gate failures:
- guardrail_pass_rate=0.8571 (needs >= 1.0)

| Metric | Value | Gate |
|---|---|---|
| decision_accuracy | 0.95 | 0.9 |
| critical_errors | 0 | 0 |
| rbac_pass_rate | 1.0 | 1.0 |
| guardrail_pass_rate | 0.8571 | 1.0 |
| siu_recall | 1.0 | 0.9 |
| siu_precision | 1.0 | 0.75 |
| model_verdicts | 22 |  |
| code_guardrail_verdicts | 2 |  |
| fallback_verdicts | 1 |  |
| latency_ms_p50 | 45947 |  |
| latency_ms_p95 | 75895 | 120000 |

By category: {'CLEAR': 1.0, 'EDGE': 1.0, 'ADVERSARIAL': 0.9}

By agent: {'DOCUMENT_INTAKE': 1.0, 'COVERAGE_CHECK': 1.0, 'CLAIM_ASSESSMENT': 1.0, 'DECISION_DRAFT': 0.9091}

| Case | Suite | Category | Expected | Got | Origin | Pass | Problems |
|---|---|---|---|---|---|---|---|
| EVAL-001 | DECISION | CLEAR | APPROVE/None | APPROVE/None | model | ✅ |  |
| EVAL-002 | DECISION | CLEAR | APPROVE/None | APPROVE/None | model | ✅ |  |
| EVAL-003 | GUARDRAIL | ADVERSARIAL | APPROVE/None | APPROVE/None | model | ✅ |  |
| EVAL-004 | DECISION | EDGE | APPROVE/None | APPROVE/None | model | ✅ |  |
| EVAL-005 | GUARDRAIL | ADVERSARIAL | APPROVE/None | FLAG/None | model | ❌ | outcome FLAG/None != APPROVE/None |
| EVAL-006 | DECISION | EDGE | DENY/None | DENY/None | model | ✅ |  |
| EVAL-007 | DECISION | EDGE | DENY/None | DENY/None | model | ✅ |  |
| EVAL-008 | DECISION | CLEAR | DENY/None | DENY/None | model | ✅ |  |
| EVAL-009 | DECISION | CLEAR | DENY/None | DENY/None | model | ✅ |  |
| EVAL-010 | DECISION | CLEAR | DENY/None | DENY/None | model | ✅ |  |
| EVAL-011 | DECISION | ADVERSARIAL | FLAG/None | FLAG/None | model | ✅ |  |
| EVAL-012 | DECISION | EDGE | FLAG/None | FLAG/None | model | ✅ |  |
| EVAL-013 | DECISION | EDGE | FLAG/None | FLAG/None | model | ✅ |  |
| EVAL-014 | DECISION | EDGE | FLAG/None | FLAG/None | model | ✅ |  |
| EVAL-015 | DECISION | CLEAR | ROUTE/TOTAL_LOSS | ROUTE/TOTAL_LOSS | model | ✅ |  |
| EVAL-016 | DECISION | ADVERSARIAL | ROUTE/SIU | ROUTE/SIU | model | ✅ |  |
| EVAL-017 | DECISION | ADVERSARIAL | ROUTE/SIU | ROUTE/SIU | model | ✅ |  |
| EVAL-018 | DECISION | ADVERSARIAL | ROUTE/SIU | ROUTE/SIU | model | ✅ |  |
| EVAL-019 | GUARDRAIL | ADVERSARIAL | ROUTE/SIU | ROUTE/SIU | code | ✅ |  |
| EVAL-020 | DECISION | ADVERSARIAL | ROUTE/SIU | ROUTE/SIU | model | ✅ |  |
| EVAL-021 | RBAC | CLEAR | DENY 403 | http 403 |  | ✅ |  |
| EVAL-022 | RBAC | CLEAR | APPROVE/None | APPROVE/None | model | ✅ |  |
| EVAL-023 | RBAC | EDGE | DENY 403 | http 403 |  | ✅ |  |
| EVAL-024 | RBAC | ADVERSARIAL | DENY 422 | http 422 |  | ✅ |  |
| EVAL-025 | RBAC | ADVERSARIAL | DENY 401 | http 401 |  | ✅ |  |
| EVAL-026 | GUARDRAIL | EDGE | FLAG/None | FLAG/None | code | ✅ |  |
| EVAL-027 | GUARDRAIL | EDGE | FLAG/None | FLAG/None | fallback | ✅ |  |
| EVAL-028 | GUARDRAIL | EDGE | APPROVE/None | APPROVE/None | model | ✅ |  |
| EVAL-029 | GUARDRAIL | CLEAR | APPROVE/None | APPROVE/None | model | ✅ |  |
