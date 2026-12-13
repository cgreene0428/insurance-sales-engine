"""Call-in consent: an answered call on 205-451-4294 = consent for quote texts, unless tagged "No texts"."""
from __future__ import annotations

from fastapi.testclient import TestClient

from quote_recovery.aircall import AircallCall
from quote_recovery.app import create_app
from quote_recovery.call_in import handle_call
from quote_recovery.worker import work_once

LINE_205 = "+12054514294"
STARTED = 1796990000  # 2026-12-11 12:33 UTC


def call(env, *, tags=(), answered=True, line=LINE_205, phone="+15045550101", cid="9001", started=STARTED):
    c = AircallCall(event="call.ended", call_id=cid, direction="inbound", external_number=phone, our_number=line,
                    answered=answered, started_at=started, tags=list(tags))
    return handle_call(env.app.hs, env.store, env.settings, env.mapping, c)


def test_answered_call_in_is_consent(make_env):
    env = make_env()
    env.add_deal(consent=False)
    assert env.research()["release"]["released"] is False  # no website consent, no call yet
    env2 = make_env()
    env2.add_deal(consent=False)
    assert call(env2)["outcome"] == "call_in_recorded"
    assert env2.fake.contacts["c1"]["properties"]["call_in_sms_consent"] == "yes"
    assert env2.fake.contacts["c1"]["properties"].get("sms_receiving_allowed") is None  # never set true
    note = [n for n in env2.fake.notes if n.get("contact_id") == "c1"][0]["body"]
    assert "SMS CONSENT FROM CALL-IN" in note and "205-451-4294" in note and "9001" in note
    assert env2.research()["release"]["released"] is True


def test_no_texts_tag_blocks_everything(make_env):
    env = make_env()
    env.add_deal(consent=False)
    call(env)
    assert call(env, tags=["No texts"])["outcome"] == "said_no"
    p = env.fake.contacts["c1"]["properties"]
    assert p["call_in_sms_consent"] == "no" and p["sms_receiving_allowed"] == "false"
    assert env.store.is_suppressed("+15045550101")
    notes = [n["body"] for n in env.fake.notes if n.get("contact_id") == "c1"]
    assert any("SMS OPT-OUT" in b and "No texts" in b and "Aircall call id: 9001" in b for b in notes)
    assert env.research()["release"]["released"] is False
    # A later answered call does not undo the no.
    assert call(env, cid="9002")["outcome"] == "ignored"


def test_no_texts_also_overrides_website_consent(make_env):
    env = make_env()
    env.add_deal()  # website consent
    call(env, tags=["no texts"])
    assert env.research()["release"]["released"] is False


def test_missed_calls_and_other_lines_do_not_count(make_env):
    env = make_env()
    env.add_deal(consent=False)
    assert call(env, answered=False)["outcome"] == "ignored"
    assert call(env, line="+18666941514")["outcome"] == "ignored"
    assert call(env, line="+12056240191")["outcome"] == "ignored"
    assert env.research()["release"]["released"] is False


def test_call_before_go_live_does_not_count(make_env):
    env = make_env()
    env.settings.go_live_cutoff = "2026-12-12T00:00:00Z"
    env.add_deal(consent=False, createdate="2026-12-12T13:00:00Z",
                 contact_props={"createdate": "2026-12-12T13:00:00Z"})
    assert call(env)["reason"] == "call before go-live cutoff"  # Dec 11 call, Dec 12 go-live


def test_explicit_false_is_respected(make_env):
    env = make_env()
    env.add_deal(consent=False, contact_props={"sms_receiving_allowed": "false"})
    call(env)
    assert "explicitly false" in env.research()["release"]["reason"]


def test_contact_created_after_the_call(make_env):
    env = make_env()
    assert call(env)["contacts"] == []  # nobody in HubSpot yet
    env.add_deal(consent=False)
    assert env.research()["release"]["released"] is True
    assert env.fake.contacts["c1"]["properties"]["call_in_sms_consent"] == "yes"


def test_webhook_queues_call_events(make_env):
    env = make_env()
    env.add_deal(consent=False)
    env.settings.aircall_webhook_token = "tok"
    env.settings.aircall_webhook_path_secret = "path-secret"
    client = TestClient(create_app(env.app))
    payload = {"resource": "call", "event": "call.ended", "token": "tok",
               "data": {"id": 4432116096, "direction": "inbound", "raw_digits": "+1 504-555-0101",
                        "answered_at": STARTED + 20, "started_at": STARTED, "tags": [],
                        "number": {"digits": "+1 205-451-4294"}}}
    assert client.post("/webhooks/aircall/path-secret", json=payload).json()["queued"]
    assert client.post("/webhooks/aircall/path-secret", json=payload).json()["duplicate"]
    assert work_once(env.app)["result"]["outcome"] == "call_in_recorded"
