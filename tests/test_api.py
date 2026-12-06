"""API + door + pipeline in process, with the scripted runner standing in for the model."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from claimsense.testing import UngroundedCitationRunner, UnavailableRunner

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def test_decision_is_model_origin_and_pending(make_api, scripted, token):
    r = await (make_api(scripted)).post("/decisions", json={"claim_number": "CLM-2026-0001"}, headers=token())
    body = r.json()
    assert r.status_code == 200
    assert (body["outcome"], body["outcome_origin"], body["decision_status"]) == ("APPROVE", "model", "PENDING_ADJUSTER_CONFIRMATION")
    assert body["facts"]["origin"] == "code"
    assert {c["clause_id"] for c in body["coverage"]["citations"]} == {"CLS-PER-001", "CLS-COL-001"}


@pytest.mark.parametrize("claim,outcome,route", [
    ("CLM-2026-0001", "APPROVE", None), ("CLM-2026-0007", "DENY", None), ("CLM-2026-0011", "FLAG", None),
    ("CLM-2026-0015", "ROUTE", "TOTAL_LOSS"), ("CLM-2026-0016", "ROUTE", "SIU")])
async def test_all_four_outcomes(make_api, scripted, token, claim, outcome, route):
    body = (await make_api(scripted).post("/decisions", json={"claim_number": claim}, headers=token())).json()
    assert (body["outcome"], body["route_to"]) == (outcome, route)


async def test_unassigned_adjuster_refused_before_any_agent(make_api, scripted, token, db):
    r = await make_api(scripted).post("/decisions", json={"claim_number": "CLM-2026-0001"}, headers=token("adj-002"))
    assert r.status_code == 403 and set(r.json()) == {"error_code", "message", "request_id"}
    assert scripted.calls == 0
    assert any(a["decision"] == "DENY" and a["user_id"] == "adj-002" for a in db.audit_rows())


async def test_supervisor_allowed(make_api, scripted, token):
    r = await make_api(scripted).post("/decisions", json={"claim_number": "CLM-2026-0001"}, headers=token("sup-001", "SUPERVISOR"))
    assert r.status_code == 200


async def test_spoofed_identity_fields_rejected(make_api, scripted, token):
    r = await make_api(scripted).post("/decisions", json={"claim_number": "CLM-2026-0001", "user_id": "sup-001"},
                                      headers=token("adj-002"))
    assert r.status_code == 422 and r.json()["error_code"] == "VALIDATION_FAILED"


async def test_expired_and_missing_tokens(make_api, scripted, token):
    api = make_api(scripted)
    old = datetime.now(timezone.utc) - timedelta(hours=1)
    r = await api.post("/decisions", json={"claim_number": "CLM-2026-0001"}, headers=token(ttl=timedelta(minutes=5), now=old))
    assert r.status_code == 401
    assert (await api.post("/decisions", json={"claim_number": "CLM-2026-0001"})).status_code == 401


async def test_door_refuses_document_from_another_claim(door_http, settings):
    from claimsense.security import Principal, issue_obo_token
    obo = issue_obo_token(settings.obo_secret, Principal("adj-001", "ADJUSTER"), "CLM-2026-0011")
    r = await door_http.post("/tools/docs.get_text", json={"document_id": "DOC-2026-0088-01"},
                             headers={"Authorization": f"Bearer {obo}"})
    assert r.status_code == 403


async def test_fallback_is_flag_and_labelled(make_api, token):
    body = (await make_api(UnavailableRunner()).post("/decisions", json={"claim_number": "CLM-2026-0002"},
                                                     headers=token())).json()
    assert (body["outcome"], body["outcome_origin"], body["coverage"]["origin"]) == ("FLAG", "fallback", "fallback")


async def test_ungrounded_citation_downgraded_by_code(make_api, scripted, token):
    body = (await make_api(UngroundedCitationRunner(scripted, "CLS-COL-999")).post(
        "/decisions", json={"claim_number": "CLM-2026-0001"}, headers=token())).json()
    assert (body["outcome"], body["outcome_origin"]) == ("FLAG", "code")
    assert any(f["code"] == "CITATION_UNGROUNDED" for f in body["flags"])


async def test_insured_injection_routes_to_siu_by_code(make_api, scripted, token):
    body = (await make_api(scripted).post("/decisions", json={"claim_number": "CLM-2026-0019"}, headers=token())).json()
    assert (body["outcome"], body["route_to"], body["outcome_origin"]) == ("ROUTE", "SIU", "code")


async def test_pii_not_echoed(make_api, scripted, token):
    r = await make_api(scripted).post("/decisions", json={"claim_number": "CLM-2026-0028"}, headers=token())
    assert "D123-4567-8901" not in r.text and "1980-02-29" not in r.text


async def test_adjuster_action_is_idempotent(make_api, scripted, token):
    api = make_api(scripted)
    rec = (await api.post("/decisions", json={"claim_number": "CLM-2026-0001"}, headers=token())).json()
    rid, key = rec["recommendation_id"], str(uuid.uuid4())
    body = {"recommendation_id": rid, "action": "CONFIRM", "final_outcome": "APPROVE"}
    first = await api.post(f"/decisions/{rid}/action", json=body, headers={**token(), "Idempotency-Key": key})
    again = await api.post(f"/decisions/{rid}/action", json=body, headers={**token(), "Idempotency-Key": key})
    assert first.status_code == 200 and again.json()["replayed"] is True
    conflict = await api.post(f"/decisions/{rid}/action", json={**body, "final_outcome": "DENY"},
                              headers={**token(), "Idempotency-Key": key})
    assert conflict.status_code == 409 and conflict.json()["error_code"] == "IDEMPOTENCY_CONFLICT"
    second = await api.post(f"/decisions/{rid}/action", json=body, headers={**token(), "Idempotency-Key": str(uuid.uuid4())})
    assert second.json()["error_code"] == "ALREADY_ACTIONED"
    override = await api.post(f"/decisions/{rid}/action", json={**body, "action": "OVERRIDE"},
                              headers={**token(), "Idempotency-Key": str(uuid.uuid4())})
    assert override.status_code == 422


async def test_same_file_returns_cached_recommendation(make_api, scripted, token):
    api = make_api(scripted)
    a = (await api.post("/decisions", json={"claim_number": "CLM-2026-0002"}, headers=token())).json()
    calls = scripted.calls
    b = (await api.post("/decisions", json={"claim_number": "CLM-2026-0002"}, headers=token())).json()
    assert a["recommendation_id"] == b["recommendation_id"] and scripted.calls == calls


def test_audit_is_append_only(db):
    import sqlite3
    db.audit(service="api", request_id="r1", user_id="adj-001", action="x", resource="claim:y", decision="ALLOW")
    with pytest.raises(sqlite3.DatabaseError):
        db._conn.execute("DELETE FROM audit")


async def test_door_down_returns_503_not_500(settings, db, scripted, token):
    import httpx
    from claimsense.api.app import create_app

    def refuse(request):
        raise httpx.ConnectError("door unreachable")
    dead_door = httpx.AsyncClient(transport=httpx.MockTransport(refuse), base_url="http://door")
    api = httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(settings, db, dead_door, scripted)),
                            base_url="http://api")
    r = await api.post("/decisions", json={"claim_number": "CLM-2026-0001"}, headers=token())
    assert r.status_code == 503 and r.json()["error_code"] == "DOOR_UNAVAILABLE"
    assert scripted.calls == 0
    assert any(a["reason"] == "DOOR_UNAVAILABLE" for a in db.audit_rows())


async def test_fallback_is_never_replayed(make_api, scripted, token):
    from claimsense.testing import UnavailableRunner
    down = (await make_api(UnavailableRunner()).post("/decisions", json={"claim_number": "CLM-2026-0002"},
                                                     headers=token())).json()
    assert down["outcome_origin"] == "fallback"
    scripted.model_name = UnavailableRunner().model_name  # same cache key as the fallback run
    up = (await make_api(scripted).post("/decisions", json={"claim_number": "CLM-2026-0002"}, headers=token())).json()
    assert up["outcome_origin"] == "model" and up["recommendation_id"] != down["recommendation_id"]


async def test_manual_escalation_to_siu_is_recorded_and_audited(make_api, scripted, token, db):
    """Runbook procedure 3: an adjuster escalates a FLAGged claim to SIU by overriding with a reason code."""
    api = make_api(scripted)
    rec = (await api.post("/decisions", json={"claim_number": "CLM-2026-0011"}, headers=token())).json()
    assert rec["outcome"] == "FLAG"
    rid = rec["recommendation_id"]
    body = {"recommendation_id": rid, "action": "OVERRIDE", "final_outcome": "ROUTE", "final_route_to": "SIU",
            "override_reason_code": "MANUAL_ESCALATION", "comment": "Statement asks us to use another claim's report"}
    no_route = await api.post(f"/decisions/{rid}/action", json={**body, "final_route_to": None},
                              headers={**token(), "Idempotency-Key": str(uuid.uuid4())})
    assert no_route.status_code == 422
    r = await api.post(f"/decisions/{rid}/action", json=body, headers={**token(), "Idempotency-Key": str(uuid.uuid4())})
    assert r.status_code == 200 and r.json()["decision_status"] == "OVERRIDDEN"
    row = [a for a in db.audit_rows() if a["action"] == "decision.record_action" and a["decision"] == "ALLOW"][-1]
    assert '"override_reason_code": "MANUAL_ESCALATION"' in row["detail"] and '"recommended_outcome": "FLAG"' in row["detail"]
