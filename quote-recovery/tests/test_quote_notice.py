"""Quote-sent heads-up text: who gets it, when, and what happens to a reply."""
from __future__ import annotations

from datetime import datetime, timezone

from quote_recovery.requirements import render_quote_sent_preview
from quote_recovery.worker import work_once

QUOTE_SENT = "51423832"
ENTERED = "hs_v2_date_entered_51423832"


def quoted(env, deal_id="d1", entered="2026-12-02T16:30:00Z", **kw):
    return env.add_deal(deal_id, stage=QUOTE_SENT, **{ENTERED: entered}, **kw)


def test_sweep_releases_heads_up_once(make_env):
    env = make_env()
    quoted(env)
    assert env.app.notice.sweep() == 1
    assert work_once(env.app)["result"]["released"] is True
    assert env.deal()["quote_sent_sms_status"] == "released"
    # Next sweep finds nothing: the deal already has a decision.
    assert env.app.notice.sweep() == 0
    assert env.app.notice.release("d1")["released"] is False


def test_no_consent_means_no_text(make_env):
    env = make_env()
    quoted(env, consent=False)
    r = env.app.notice.release("d1")
    assert r["released"] is False and "no verbal consent recorded" in r["reason"]
    assert env.deal()["quote_sent_sms_status"] == "not_eligible_for_sms"
    assert env.fake.tasks == []  # quote was emailed; no call task


def test_stop_blocks_heads_up(make_env):
    env = make_env()
    quoted(env)
    env.inbound("STOP")
    assert env.app.notice.release("d1")["released"] is False
    assert env.deal()["quote_sent_sms_status"] == "not_eligible_for_sms"


def test_only_new_business_quote_sent_and_recent(make_env):
    env = make_env()
    quoted(env, "d1", pipeline="999")
    quoted(env, "d2", contact_id="c2", phone="+15045550102")
    env.fake.deals["d2"]["properties"]["dealstage"] = "148316323"  # already moved on to Quote Opened
    quoted(env, "d3", contact_id="c3", phone="+15045550103", entered="2026-11-29T16:00:00Z")  # 3 days old
    assert env.app.notice.release("d1")["reason"] == "not in New Business pipeline"
    assert env.app.notice.release("d2")["reason"] == "deal is no longer in Quote Sent"
    assert env.app.notice.release("d3")["reason"] == "quote was sent too long ago"


def test_go_live_cutoff(make_env):
    env = make_env()
    env.settings.go_live_cutoff = "2026-12-01"
    quoted(env, createdate="2026-11-20T10:00:00Z")
    assert "go-live" in env.app.notice.release("d1")["reason"]


def test_held_overnight_then_sent(make_env):
    env = make_env()
    env.clock = datetime(2026, 12, 3, 2, 0, tzinfo=timezone.utc)  # 9pm Eastern
    quoted(env, entered="2026-12-03T01:55:00Z")
    r = env.app.notice.release("d1")
    assert r["released"] is False and r["reason"] == "outside send window"
    assert r["scheduled_for"].startswith("2026-12-03T14:00")  # 8am Central at the Louisiana address
    assert not env.deal().get("quote_sent_sms_status")
    env.clock = datetime(2026, 12, 3, 14, 5, tzinfo=timezone.utc)
    assert env.app.notice.release("d1")["released"] is True


def test_reply_to_heads_up_creates_task_only(make_env):
    env = make_env()
    quoted(env)
    env.app.notice.release("d1")
    before = dict(env.deal())
    out = env.inbound("Got it, thanks! Does this include contents?")
    assert out["outcome"] == "notice_reply" and out["deal_id"] == "d1"
    assert env.deal() == before
    assert env.fake.tasks[-1]["subject"] == "Customer replied to the quote-sent text - reply to them"
    assert "contents" not in env.fake.tasks[-1]["body"]  # message text stays in Aircall


def test_message_wording_is_gsm7():
    msg = render_quote_sent_preview("Robert")
    assert msg.startswith("Hi Robert, this is Chris with The Flood Insurance Guru.")
    assert msg.endswith("Reply STOP to opt out.")
    gsm = set("@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§"
              "¿abcdefghijklmnopqrstuvwxyzäöñüà")
    assert set(msg) <= gsm


def test_realtor_or_lender_deal_gets_no_text(make_env):
    # "Are You A?" lives on the deal in this portal (verified 2026-12-14).
    for role in ("Realtor", "Lender", "Insurance Agent"):
        env = make_env()
        quoted(env, are_you_a_=role)
        r = env.app.notice.release("d1")
        assert r["released"] is False and f"deal role '{role}'" in r["reason"]
    env = make_env()
    quoted(env, are_you_a_="Potential Homeowner")
    assert env.app.notice.release("d1")["released"] is True
