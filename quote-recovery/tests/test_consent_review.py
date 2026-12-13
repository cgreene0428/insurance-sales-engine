"""AI consent review of call transcripts. Synthetic transcripts only."""
from __future__ import annotations

from fastapi.testclient import TestClient

from quote_recovery.app import create_app
from quote_recovery.consent_review import ConsentReview, ScriptedConsentClassifier, decide, parse_transcript
from quote_recovery.worker import work_once

STARTED = 1796990000
Q = "Is it OK if we text you about your quote at this number?"


class FakeAircall:
    def __init__(self):
        self.calls, self.transcripts, self.tagged = {}, {}, []
        self.tags = [{"id": 11, "name": "Texts OK"}, {"id": 12, "name": "No texts"}]

    def add(self, cid, lines, phone="+1 504-555-0101", tags=()):
        self.calls[cid] = {"id": int(cid), "direction": "inbound", "raw_digits": phone, "started_at": STARTED,
                           "answered_at": STARTED + 5, "number": {"digits": "+1 205-451-4294"},
                           "tags": [{"name": t} for t in tags]}
        self.transcripts[cid] = {"transcription": {"content": {"language": "en", "utterances": [
            {"participant_type": who, "text": text, "start_time": t} for (who, text, t) in lines]}}}

    def get_call(self, cid):
        return self.calls.get(cid, {})

    def get_transcription(self, cid):
        return self.transcripts.get(cid, {})

    def list_tags(self):
        return self.tags

    def tag_call(self, cid, ids):
        self.tagged.append((cid, ids))


YES_CALL = [("internal", "Thanks for calling The Flood Insurance Guru.", 0.0),
            ("internal", Q, 95.0),
            ("external", "Yeah, that's fine, text me.", 98.5)]
YES_RESULT = {"consent_asked": True, "customer_answer": "yes", "agent_question": Q,
              "customer_quote": "Yeah, that's fine, text me.", "certain": True, "reason": "customer agreed"}


def setup(make_env, result, lines=YES_CALL, tags=(), mode="sandbox"):
    env = make_env(mode=mode)
    env.add_deal(consent=False)
    ac = FakeAircall()
    ac.add("500", lines, tags=tags)
    key = " | ".join(t for (who, t, _) in lines if who == "external")
    clf = ScriptedConsentClassifier({key: result})
    env.app.consent_review = ConsentReview(env.app.hs, env.store, env.settings, env.mapping, ac, clf)
    return env, ac, clf


def test_parse_transcript_speakers():
    utts = parse_transcript({"transcription": {"content": {"utterances": [
        {"participant_type": "internal", "text": "Hi", "start_time": 1},
        {"participant_type": "external", "text": "Hello", "start_time": 2}]}}})
    assert [(u.speaker, u.text, u.start) for u in utts] == [("agent", "Hi", 1.0), ("customer", "Hello", 2.0)]


def test_clear_yes_tags_call_and_records_consent(make_env):
    env, ac, clf = setup(make_env, YES_RESULT)
    out = env.app.consent_review.run("500")
    assert out["outcome"] == "tagged_yes"
    assert ac.tagged == [("500", [11])]
    assert env.fake.contacts["c1"]["properties"]["call_in_sms_consent"] == "yes"
    note = [n["body"] for n in env.fake.notes if n.get("contact_id") == "c1"][0]
    assert "AI consent review" in note and "1:38" in note and "text me" in note
    assert env.research()["release"]["released"] is True
    # Only masked transcript text reached the classifier.
    assert all("504" not in u.text or "[number]" in u.text for u in clf.calls[0])


def test_clear_no_blocks(make_env):
    lines = [("internal", Q, 10.0), ("external", "No, please don't text me.", 12.0)]
    res = {**YES_RESULT, "customer_answer": "no", "customer_quote": "please don't text me"}
    env, ac, _ = setup(make_env, res, lines)
    assert env.app.consent_review.run("500")["outcome"] == "tagged_no"
    assert ac.tagged == [("500", [12])]
    assert env.store.is_suppressed("+15045550101")
    assert env.fake.contacts["c1"]["properties"]["call_in_sms_consent"] == "no"


def test_quote_not_in_customer_lines_goes_to_review(make_env):
    res = {**YES_RESULT, "customer_quote": "Absolutely, text me anytime"}  # invented
    env, ac, _ = setup(make_env, res)
    assert env.app.consent_review.run("500")["outcome"] == "review"
    assert ac.tagged == [] and env.store.exceptions()[-1]["kind"] == "consent_unclear"
    assert env.research()["release"]["released"] is False


def test_agents_yes_is_not_the_customers_yes(make_env):
    lines = [("internal", Q, 10.0), ("internal", "Yeah, that's fine, text me.", 11.0), ("external", "Okay bye", 12.0)]
    env, ac, _ = setup(make_env, YES_RESULT, lines)
    assert env.app.consent_review.run("500")["outcome"] == "review"
    assert ac.tagged == []


def test_yes_before_the_question_is_not_consent():
    utts = parse_transcript({"utterances": [
        {"participant_type": "external", "text": "Yeah, that's fine, text me.", "start_time": 5},
        {"participant_type": "internal", "text": Q, "start_time": 50}]})
    assert decide(YES_RESULT, utts)[0] == "review"


def test_uncertain_and_not_asked(make_env):
    env, ac, _ = setup(make_env, {**YES_RESULT, "certain": False})
    assert env.app.consent_review.run("500")["outcome"] == "review"
    env2, ac2, _ = setup(make_env, {**YES_RESULT, "consent_asked": False, "customer_answer": "not_asked",
                                    "customer_quote": "", "agent_question": ""})
    assert env2.app.consent_review.run("500")["outcome"] == "not_asked"
    assert ac.tagged == ac2.tagged == []


def test_agent_tag_wins(make_env):
    env, ac, clf = setup(make_env, YES_RESULT, tags=("No texts",))
    assert env.app.consent_review.run("500")["reason"] == "agent already tagged the call"
    assert clf.calls == [] and ac.tagged == []


def test_no_aircall_tag_outside_live(make_env):
    env, ac, _ = setup(make_env, YES_RESULT, mode="dry_run")
    env.app.consent_review.run("500")
    assert ac.tagged == []
    assert any(w["operation"] == "tag_call" for w in env.store.dry_run_writes())


def test_reviewed_once(make_env):
    env, ac, clf = setup(make_env, YES_RESULT)
    env.app.consent_review.run("500")
    assert env.app.consent_review.run("500")["reason"] == "already reviewed"
    assert len(clf.calls) == 1


def test_transcription_webhook_queues_review(make_env):
    env, ac, _ = setup(make_env, YES_RESULT)
    env.settings.aircall_webhook_token = "tok"
    env.settings.aircall_webhook_path_secret = "path-secret"
    client = TestClient(create_app(env.app))
    payload = {"resource": "conversation_intelligence", "event": "transcription.created", "token": "tok",
               "data": {"id": "1", "call_id": "500", "call_uuid": "CAx"}}
    assert client.post("/webhooks/aircall/path-secret", json=payload).json()["queued"]
    assert client.post("/webhooks/aircall/path-secret", json=payload).json()["duplicate"]
    assert work_once(env.app)["result"]["outcome"] == "tagged_yes"
