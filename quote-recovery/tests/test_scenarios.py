"""The 15 required scenarios, end to end against the in-memory CRM."""
from __future__ import annotations

from fastapi.testclient import TestClient

from conftest import APPROVED, EXCLUDED_205, provider
from quote_recovery.app import create_app
from quote_recovery.worker import work_once

BUILDING = ["year_built", "square_footage", "foundation_type", "number_of_floors"]

FULL = "It was built in 1998, is 2400 square feet, has a crawl space and is 2 stories."
FULL_X = {"extracted_fields": [
    {"field": "year_built", "value": "1998", "evidence": "built in 1998", "certain": True},
    {"field": "square_footage", "value": "2400", "evidence": "2400 square feet", "certain": True},
    {"field": "foundation_type", "value": "Crawl space", "evidence": "has a crawl space", "certain": True},
    {"field": "number_of_floors", "value": "2", "evidence": "2 stories", "certain": True}]}


def released(env, deal_id="d1"):
    res = env.research(deal_id)
    assert res["release"]["released"], res
    return res


def test_01_customer_provides_every_field(make_env):
    env = make_env({FULL: FULL_X})
    env.add_deal()
    r = released(env)
    assert r["release"]["sms_preview"].startswith("Hi [First name], it's The Flood Insurance Guru about your flood quote.")
    assert "the year it was built" in r["release"]["summary"]
    assert env.deal()["sms_info_request_status"] == "released"
    assert env.deal()["missing_info_owner"] == "insured"
    assert env.deal()["blocked_reason"] == "missing_insured_info"
    out = env.inbound(FULL)
    assert out["routed"] == "quoting_queue"
    assert "reply to thank them" in env.fake.tasks[-1]["subject"]   # agent replies; no automated text
    d = env.deal()
    assert d["year_built"] == "1998" and d["building_square_footgae"] == 2400
    assert d["foundation_type"] == "Crawl space" and d["number_of_stories"] == 2
    assert d["dealstage"] == "51423834"  # back to Quote Requested, NOT Quote Ready
    assert not d["missing_information"] and not d["missing_information_summary"] and not d["blocked_reason"]
    assert d["sms_info_request_status"] == "completed"
    audit = [a for a in env.store.audit_rows("d1") if a["source"] == "sms_reply" and a["property"] == "year_built"]
    assert audit and audit[0]["evidence"] == "built in 1998" and audit[0]["original_value"] is None


def test_02_one_of_several_fields(make_env):
    msg = "It's 1850 sq ft"
    env = make_env({msg: {"extracted_fields": [
        {"field": "square_footage", "value": "1850", "evidence": "1850 sq ft", "certain": True}],
        "remaining_missing_fields": ["year_built", "foundation_type", "number_of_floors"]}})
    env.add_deal()
    released(env)
    out = env.inbound(msg)
    d = env.deal()
    assert d["building_square_footgae"] == 1850
    assert out["routed"] == "sales_review"
    assert set(d["missing_information"].split(";")) == {"year_built", "foundation_type", "number_of_floors"}
    assert "square footage" not in d["missing_information_summary"]
    assert d["missing_info_owner"] == "insured" and d["blocked_reason"] == "missing_insured_info"
    assert d["sms_info_request_status"] == "reply_received"
    assert env.fake.tasks and "partial reply" in env.fake.tasks[-1]["subject"]
    # automation does not immediately re-send another request
    assert env.research()["release"]["released"] is False


def test_03_ambiguous_information(make_env):
    msg = "I think it's around 2000 sq ft, maybe built in the 90s"
    env = make_env({msg: {"extracted_fields": [
        {"field": "square_footage", "value": "2000", "evidence": "around 2000 sq ft", "certain": False}],
        "requires_human_review": True, "review_reason": "hedged"}})
    env.add_deal()
    released(env)
    out = env.inbound(msg)
    assert out["written"] == {}
    assert env.deal().get("building_square_footgae") is None
    assert env.deal()["sms_info_request_status"] == "human_review"
    assert any("NOT APPLIED square_footage" in t["body"] for t in env.fake.tasks)


def test_04_contradicts_existing_value(make_env):
    msg = "It was built in 2005, 1600 square feet"
    env = make_env({msg: {"extracted_fields": [
        {"field": "year_built", "value": "2005", "evidence": "built in 2005", "certain": True},
        {"field": "square_footage", "value": "1600", "evidence": "1600 square feet", "certain": True}]}})
    env.add_deal(year_built="1998")
    released(env)
    env.inbound(msg)
    d = env.deal()
    assert d["year_built"] == "1998"                      # verified value NOT overwritten
    assert d["building_square_footgae"] == 1600          # non-conflicting field still applied
    assert d["sms_info_request_status"] == "human_review"
    assert any("CONFLICT year_built" in t["body"] for t in env.fake.tasks)


def test_05_information_across_multiple_texts(make_env):
    m1, m2 = "built in 1998", "and it's 2400 sq ft on a slab, single story"
    env = make_env({
        m1: {"extracted_fields": [{"field": "year_built", "value": "1998", "evidence": "built in 1998", "certain": True}]},
        m2: {"extracted_fields": [
            {"field": "year_built", "value": "1998", "evidence": "built in 1998", "certain": True},
            {"field": "square_footage", "value": "2400", "evidence": "2400 sq ft", "certain": True},
            {"field": "foundation_type", "value": "Slab", "evidence": "on a slab", "certain": True},
            {"field": "number_of_floors", "value": "1", "evidence": "single story", "certain": True}]}})
    env.add_deal()
    released(env)
    assert env.inbound(m1, mid="m1")["routed"] == "sales_review"
    assert env.deal()["year_built"] == "1998"
    out = env.inbound(m2, mid="m2")
    assert out["routed"] == "quoting_queue"
    assert ("year_built", "noop", "matches existing value") in out["decisions"]
    # history reached the extractor on the second message
    assert env.extractor.calls[-1].history[-1] == {"from": "customer", "text": m1}


def test_06_customer_asks_insurance_question(make_env):
    msg = "Does flood insurance cover my basement? Is it cheaper than my current policy?"
    env = make_env({msg: {"intent": "question", "customer_questions": [
        "Does flood insurance cover my basement?", "Is it cheaper than my current policy?"]}})
    env.add_deal()
    released(env)
    out = env.inbound(msg)
    assert out["written"] == {}
    t = env.fake.tasks[-1]
    assert "asked a question" in t["subject"] and "cover my basement" in t["body"]
    assert env.deal()["sms_info_request_status"] == "human_review"


def test_07_stop(make_env):
    env = make_env()
    env.add_deal()
    released(env)
    out = env.inbound("STOP")
    assert out["outcome"] == "suppressed"
    assert env.store.is_suppressed("+15045550101")
    assert env.fake.contacts["c1"]["properties"]["sms_receiving_allowed"] == "false"
    assert env.deal()["sms_info_request_status"] == "suppressed"
    # future automated requests are blocked even if consent property were restored
    env.fake.contacts["c1"]["properties"]["sms_receiving_allowed"] = "true"
    env.fake.add_deal("d2", {**env.deal(), "sms_info_request_status": None, "dealstage": "1457083702"}, ["c1"])
    env.allow_all()
    r = env.research("d2")
    assert r["release"]["released"] is False


def test_07b_natural_language_revocation(make_env):
    env = make_env()
    env.add_deal()
    released(env)
    assert env.inbound("please stop texting me")["outcome"] == "suppressed"


def test_08_multiple_active_deals(make_env):
    env = make_env({FULL: FULL_X})
    env.add_deal("d1")
    env.add_deal("d2", contact_id="c1")  # same insured, second active deal
    released(env, "d1")
    out = env.inbound(FULL)
    assert out["outcome"] == "exception" and out["kind"] == "multiple_active_deals"
    assert env.deal("d1").get("year_built") is None and env.deal("d2").get("year_built") is None
    assert env.store.exceptions()[-1]["kind"] == "multiple_active_deals"


def test_09_duplicate_webhook_event(make_env):
    env = make_env({FULL: FULL_X})
    env.add_deal()
    released(env)
    env.settings.aircall_webhook_token = "tok"
    env.settings.aircall_webhook_path_secret = "path-secret"
    client = TestClient(create_app(env.app))
    payload = {"resource": "message", "event": "message.received", "token": "tok",
               "data": {"id": "aircall-123", "direction": "inbound", "external_number": "+1 504-555-0101",
                        "body": FULL, "number": {"digits": "+1 866-694-1514"}}}
    assert client.post("/webhooks/aircall/path-secret", json=payload).json()["queued"]
    assert client.post("/webhooks/aircall/path-secret", json=payload).json()["duplicate"]
    assert client.post("/webhooks/aircall/wrong", json=payload).status_code == 404
    assert client.post("/webhooks/aircall/path-secret", json={**payload, "token": "bad"}).status_code == 401
    assert work_once(env.app)["result"]["routed"] == "quoting_queue"
    assert work_once(env.app) is None
    assert len(env.extractor.calls) == 1


def test_10_hubspot_temporary_failure(make_env):
    env = make_env({FULL: FULL_X})
    env.add_deal()
    released(env)
    env.store.record_inbound_event("message.received:x1", "message.received")
    env.store.enqueue("aircall_event", {"dedupe_key": "message.received:x1", "message": {
        "event": "message.received", "message_id": "x1", "direction": "inbound",
        "external_number": "+15045550101", "our_number": APPROVED, "body": FULL, "created_at": None}})
    env.fake.fail_next = 1
    first = work_once(env.app)
    assert "retry_in" in first
    env.store._q("UPDATE jobs SET next_run_at=0")
    second = work_once(env.app)
    assert second["result"]["routed"] == "quoting_queue"
    assert env.deal()["year_built"] == "1998"


def test_10b_retries_exhausted_go_to_exception_queue(make_env):
    env = make_env()
    env.add_deal()
    env.settings.max_job_attempts = 2
    env.store.enqueue("research", {"deal_id": "d1"})
    env.fake.fail_next = 100
    work_once(env.app)
    env.store._q("UPDATE jobs SET next_run_at=0")
    assert work_once(env.app)["error"] == "retries_exhausted"
    assert env.store.exceptions()[-1]["kind"] == "retries_exhausted"


def test_11_reply_after_deal_closure(make_env):
    env = make_env({FULL: FULL_X})
    env.add_deal()
    released(env)
    env.deal()["dealstage"] = "51428205"  # Closed Lost
    out = env.inbound(FULL)
    assert out["kind"] == "reply_after_ineligible"
    assert env.deal().get("year_built") is None
    assert env.extractor.calls == []


def test_12_no_valid_sms_consent(make_env):
    env = make_env()
    env.add_deal(consent=False)
    r = env.research()
    assert r["release"]["released"] is False
    assert env.deal()["sms_info_request_status"] == "not_eligible_for_sms"
    assert env.store.correlations_for_deal("d1") == []
    assert "call customer" in env.fake.tasks[-1]["subject"]


def test_12b_consent_from_unapproved_form_or_other_phone(make_env):
    from conftest import consent_history
    env = make_env()
    env.add_deal(history=consent_history("+15045550101", label="Sign me up for the newsletter"))
    assert env.research()["release"]["reason"].startswith("consent captured by a form that is not approved")
    env2 = make_env()
    env2.add_deal(history=consent_history("+15045559999"))
    assert env2.research()["release"]["reason"].startswith("consented phone does not match the recipient phone")


def test_12c_realtor_contact_is_not_texted(make_env):
    env = make_env()
    env.add_deal(contact_props={"are_you_a_": "Realtor"})
    assert "not the insured" in env.research()["release"]["reason"]


def test_13_research_resolves_everything(make_env):
    addr = "100 Test Lane, Testville, LA 70000"
    env = make_env(providers=[provider({addr: {"year_built": 1987, "square_footage": 1720,
                                               "foundation_type": "Slab", "number_of_floors": 1}})])
    env.add_deal(missing_information="year_built;square_footage", missing_information_summary="internal note",
                 missing_info_owner="agency_research")
    r = env.research()
    assert r["outcome"] == "complete"
    d = env.deal()
    assert d["year_built"] == "1987" and d["building_square_footgae"] == 1720
    assert not d["missing_information"] and not d["missing_information_summary"]
    assert d["dealstage"] == "51423834"
    assert env.store.correlations_for_deal("d1") == []
    assert "TEST county assessor" in env.fake.notes[0]["body"]
    assert d["data_last_researched"]


def test_13b_research_never_overwrites(make_env):
    addr = "100 Test Lane, Testville, LA 70000"
    env = make_env(providers=[provider({addr: {"year_built": 1987}})])
    env.add_deal(year_built="1990")
    env.research()
    assert env.deal()["year_built"] == "1990"


def test_14_concurrent_edit_during_processing(make_env):
    env = make_env({FULL: FULL_X})
    env.add_deal()
    released(env)
    calls = {"n": 0}

    def other_user(fake, deal_id):
        calls["n"] += 1
        # reads: 1 = match/eligibility, 2 = processing snapshot, 3 = pre-write re-read
        if calls["n"] == 3:
            fake.deals[deal_id]["properties"]["foundation_type"] = "Basement"
    env.fake.read_hooks.append(other_user)
    out = env.inbound(FULL)
    env.fake.read_hooks.clear()
    assert out["kind"] == "concurrent_update"
    assert env.deal().get("year_built") is None
    assert env.deal()["foundation_type"] == "Basement"


def test_15_sms_on_excluded_205_number(make_env):
    env = make_env({FULL: FULL_X})
    env.add_deal()
    released(env)
    out = env.inbound(FULL, our=EXCLUDED_205)
    assert out["kind"] == "excluded_number"
    assert env.deal().get("year_built") is None and env.extractor.calls == []
    assert env.inbound(FULL, our="+18005550000")["kind"] == "unapproved_number"


def test_duplicate_release_prevented(make_env):
    env = make_env()
    env.add_deal()
    released(env)
    second = env.research()
    assert second["release"]["released"] is False
    assert len(env.store.correlations_for_deal("d1")) == 1


def test_dont_know_is_not_asked_again(make_env):
    msg = "No idea what the foundation is. Built 1975, 1200 sq ft, one story"
    env = make_env({msg: {"intent": "dont_know", "unknown_fields": ["foundation_type"], "extracted_fields": [
        {"field": "year_built", "value": "1975", "evidence": "Built 1975", "certain": True},
        {"field": "square_footage", "value": "1200", "evidence": "1200 sq ft", "certain": True},
        {"field": "number_of_floors", "value": "1", "evidence": "one story", "certain": True}]}})
    env.add_deal()
    released(env)
    env.inbound(msg)
    d = env.deal()
    assert d["missing_information"] == "foundation_type" and d["missing_info_owner"] == "agency_research"
    assert "research needed" in env.fake.tasks[-1]["subject"]
    assert env.research()["release"]["reason"] == "nothing customer-requestable"


def test_unmatched_sender_changes_nothing(make_env):
    env = make_env({FULL: FULL_X})
    env.add_deal()
    out = env.inbound(FULL)  # no request was ever released
    assert out["kind"] == "unmatched_sender"
    assert env.fake.write_log == []


def test_dry_run_sends_nothing(make_env):
    env = make_env({FULL: FULL_X}, mode="dry_run")
    env.add_deal()
    env.app.hs.deal_allow = set()
    env.app.hs.contact_allow = set()
    r = env.research()
    assert r["release"]["released"]
    out = env.inbound(FULL)
    assert out["routed"] == "quoting_queue"
    assert env.fake.write_log == [] and env.fake.tasks == [] and env.fake.notes == []
    assert any(w["payload"].get("year_built") == "1998" for w in env.store.dry_run_writes())


def test_go_live_cutoff_excludes_existing_deals_and_contacts(make_env):
    env = make_env()
    env.settings.go_live_cutoff = "2026-12-20T00:00:00Z"
    env._rebuild()
    env.add_deal("old", contact_id="c_old", createdate="2026-12-01T10:00:00Z")
    r = env.research("old")
    assert r["outcome"] == "ineligible" and r["reason"] == "deal created before go-live cutoff"
    assert env.store.correlations_for_deal("old") == []
    assert env.deal("old").get("sms_info_request_status") in (None, "")

    env.add_deal("new_deal_old_contact", contact_id="c_prev", phone="+15045550111",
                 createdate="2026-12-21T10:00:00Z", contact_props={"createdate": "2025-05-01T00:00:00Z"})
    r = env.research("new_deal_old_contact")
    assert r["release"]["released"] is False and "go-live" in r["release"]["reason"]

    env.add_deal("new", contact_id="c_new", phone="+15045550122", createdate="2026-12-21T10:00:00Z",
                 contact_props={"createdate": "2026-12-21T09:59:00Z"})
    assert env.research("new")["release"]["released"] is True


def test_any_reply_stops_the_reminder(make_env):
    # Reminder rule (owner, 2026-12-13): the workflow reminder only goes out while the
    # status is still 'released', i.e. the customer has not replied with the information.
    for body, script in [
        ("1985", {"intent": "provide_information", "extracted_fields": [
            {"field": "year_built", "value": "1985", "evidence": "1985", "certain": True}],
            "unknown_fields": [], "customer_questions": []}),
        ("Is flood insurance required for my loan?", {"intent": "question", "extracted_fields": [],
            "unknown_fields": [], "customer_questions": ["Is flood insurance required for my loan?"]}),
    ]:
        env = make_env({body: script})
        env.add_deal()
        released(env)
        assert env.deal()["sms_info_request_status"] == "released"
        env.inbound(body)
        assert env.deal()["sms_info_request_status"] != "released"


def _watch(env):
    from quote_recovery.stage_watch import check_stage_changes
    return check_stage_changes(env.app.hs, env.store, env.mapping, env.settings)


def test_reminder_stopped_when_stage_changes(make_env):
    env = make_env()
    env.add_deal(stage="1457083702")
    released(env)
    assert _watch(env) == []                                   # same stage: reminder stays eligible
    assert env.deal()["sms_info_request_status"] == "released"
    env.deal()["dealstage"] = "1457083701"            # agent moves it to another Need Info stage
    out = _watch(env)
    assert out == [{"deal_id": "d1", "from": "1457083702", "to": "1457083701"}]
    assert env.deal()["sms_info_request_status"] in ("", None)  # workflow branch now fails: no reminder
    assert env.store.correlations_for_deal("d1")[0]["status"] == "stage_changed"
    assert _watch(env) == []                                    # idempotent


def test_reply_after_stage_change_is_still_captured(make_env):
    msg = "Built in 1985"
    env = make_env({msg: {"extracted_fields": [
        {"field": "year_built", "value": "1985", "evidence": "Built in 1985", "certain": True}]}})
    env.add_deal(stage="1457083702")
    released(env)
    env.deal()["dealstage"] = "1457083701"
    _watch(env)
    out = env.inbound(msg)
    assert out.get("outcome") != "exception", out
    assert env.deal()["year_built"] == "1985"


def test_stage_watch_ignores_deals_that_replied(make_env):
    env = make_env({"hello": {"intent": "question", "customer_questions": ["hello"]}})
    env.add_deal(stage="1457083702")
    released(env)
    env.inbound("hello")
    env.deal()["dealstage"] = "1457083701"
    assert _watch(env) == []


def test_stop_documents_contact_record(make_env):
    env = make_env()
    env.add_deal()
    released(env)
    assert env.inbound("STOP")["outcome"] == "suppressed"
    notes = [n for n in env.fake.notes if n.get("contact_id") == "c1"]
    assert len(notes) == 1
    body = notes[0]["body"]
    assert "SMS OPT-OUT" in body and "removed from all future SMS" in body and "0101" in body
    assert "STOP" in body and "+1 504" not in body  # only the last 4 digits
    assert env.fake.contacts["c1"]["properties"]["sms_receiving_allowed"] == "false"
    assert env.deal()["sms_info_request_status"] == "suppressed"
    # A second STOP from the same number does not add a second note.
    env.inbound("STOP")
    assert len([n for n in env.fake.notes if n.get("contact_id") == "c1"]) == 1


def test_stop_blocks_future_texts_even_if_consent_reset(make_env):
    env = make_env()
    env.add_deal()
    released(env)
    env.inbound("STOP")
    # Someone later flips consent back on and the deal re-enters a monitored stage.
    env.fake.contacts["c1"]["properties"]["sms_receiving_allowed"] = "true"
    env.fake.add_deal("d2", {**env.deal(), "sms_info_request_status": None, "dealstage": "1457083702"}, ["c1"])
    env.allow_all()
    assert env.research("d2")["release"]["released"] is False


def test_missing_info_text_skips_realtor_deal(make_env):
    env = make_env()
    env.add_deal(are_you_a_="Realtor")
    r = env.research()["release"]
    assert r["released"] is False and "deal role 'Realtor'" in r["reason"]
