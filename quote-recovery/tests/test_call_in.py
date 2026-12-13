"""Verbal SMS consent on calls: only what the agent records counts; an answered call alone does not."""
from __future__ import annotations

from fastapi.testclient import TestClient

from quote_recovery.aircall import AircallCall
from quote_recovery.app import create_app
from quote_recovery.call_in import handle_call
from quote_recovery.worker import work_once

LINE_205 = "+12054514294"
STARTED = 1796990000  # 2026-12-11 12:33 UTC


def call(env, *, tags=(), phone="+15045550101", cid="9001", started=STARTED, direction="inbound"):
    c = AircallCall(event="call.tagged", call_id=cid, direction=direction, external_number=phone, our_number=LINE_205,
                    answered=True, started_at=started, tags=list(tags))
    return handle_call(env.app.hs, env.store, env.settings, env.mapping, c)


def agent_yes(at="2026-12-11T12:40:00.000Z"):
    return {"call_in_sms_consent": [{"value": "yes", "timestamp": at, "sourceType": "CRM_UI", "sourceId": "user-1"}]}


def test_answered_call_alone_is_not_consent(make_env):
    env = make_env()
    env.add_deal(consent=False)
    assert call(env)["reason"] == "no consent tag on the call"
    r = env.research()["release"]
    assert r["released"] is False and "no verbal consent recorded" in r["reason"]


def test_texts_ok_tag_is_consent(make_env):
    env = make_env()
    env.add_deal(consent=False)
    assert call(env, tags=["Texts OK"])["outcome"] == "verbal_consent_recorded"
    p = env.fake.contacts["c1"]["properties"]
    assert p["call_in_sms_consent"] == "yes" and p.get("sms_receiving_allowed") is None  # never set true
    note = [n for n in env.fake.notes if n.get("contact_id") == "c1"][0]["body"]
    assert "SMS CONSENT GIVEN ON A CALL" in note and "Texts OK" in note and "9001" in note
    assert env.research()["release"]["released"] is True


def test_outbound_call_tag_counts_too(make_env):
    env = make_env()
    env.add_deal(consent=False)
    call(env, tags=["texts ok"], direction="outbound")
    assert env.research()["release"]["released"] is True


def test_agent_sets_yes_in_hubspot(make_env):
    env = make_env()
    env.add_deal(consent=False, contact_props={"call_in_sms_consent": "yes"}, history=agent_yes())
    assert env.research()["release"]["released"] is True


def test_phone_changed_after_verbal_consent(make_env):
    env = make_env()
    hist = {**agent_yes(), "phone": [{"value": "+15045550101", "timestamp": "2026-12-12T09:00:00.000Z",
                                      "sourceType": "CRM_UI"}]}
    env.add_deal(consent=False, contact_props={"call_in_sms_consent": "yes"}, history=hist)
    assert "phone changed after verbal consent" in env.research()["release"]["reason"]


def test_no_texts_tag_blocks_everything(make_env):
    env = make_env()
    env.add_deal()  # even with website consent
    assert call(env, tags=["No texts"])["outcome"] == "said_no"
    p = env.fake.contacts["c1"]["properties"]
    assert p["call_in_sms_consent"] == "no" and p["sms_receiving_allowed"] == "false"
    assert env.store.is_suppressed("+15045550101")
    notes = [n["body"] for n in env.fake.notes if n.get("contact_id") == "c1"]
    assert any("SMS OPT-OUT" in b and "No texts" in b and "Aircall call id: 9001" in b for b in notes)
    assert env.research()["release"]["released"] is False


def test_both_tags_means_no(make_env):
    env = make_env()
    env.add_deal(consent=False)
    assert call(env, tags=["Texts OK", "No texts"])["outcome"] == "said_no"


def test_yes_after_opt_out_goes_to_review(make_env):
    env = make_env()
    env.add_deal(consent=False)
    call(env, tags=["No texts"])
    assert call(env, tags=["Texts OK"], cid="9002")["outcome"] == "exception"
    assert env.store.exceptions()[-1]["kind"] == "verbal_yes_after_opt_out"
    assert env.research()["release"]["released"] is False


def test_tag_before_go_live_does_not_count(make_env):
    env = make_env()
    env.settings.go_live_cutoff = "2026-12-12T00:00:00Z"
    env.add_deal(consent=False)
    assert call(env, tags=["Texts OK"])["reason"] == "call before go-live cutoff"


def test_explicit_false_is_respected(make_env):
    env = make_env()
    env.add_deal(consent=False, contact_props={"sms_receiving_allowed": "false"})
    call(env, tags=["Texts OK"])
    assert "explicitly false" in env.research()["release"]["reason"]


def test_contact_created_after_the_tagged_call(make_env):
    env = make_env()
    assert call(env, tags=["Texts OK"])["contacts"] == []  # nobody in HubSpot yet
    env.add_deal(consent=False)
    assert env.research()["release"]["released"] is True
    assert env.fake.contacts["c1"]["properties"]["call_in_sms_consent"] == "yes"


def test_webhook_queues_call_events(make_env):
    env = make_env()
    env.add_deal(consent=False)
    env.settings.aircall_webhook_token = "tok"
    env.settings.aircall_webhook_path_secret = "path-secret"
    client = TestClient(create_app(env.app))
    payload = {"resource": "call", "event": "call.tagged", "token": "tok",
               "data": {"id": 4432116096, "direction": "inbound", "raw_digits": "+1 504-555-0101",
                        "answered_at": STARTED + 20, "started_at": STARTED, "tags": [{"id": 1, "name": "Texts OK"}],
                        "number": {"digits": "+1 205-451-4294"}}}
    assert client.post("/webhooks/aircall/path-secret", json=payload).json()["queued"]
    assert client.post("/webhooks/aircall/path-secret", json=payload).json()["duplicate"]
    assert work_once(env.app)["result"]["outcome"] == "verbal_consent_recorded"
