# FIG Quote Recovery: HubSpot + Aircall + Claude

A closed loop for flood quote requests that are missing information:

1. **Research first.** Read the deal, work out which required quote inputs are missing, and reuse the Quoting Agent's research (`data_last_researched`). Optional approved research providers fill **blank** fields only, and every source is recorded.
2. **Summarize.** Write the existing `missing_information`, `missing_information_summary`, `missing_info_owner` and `blocked_reason` properties. The summary comes from fixed phrases, never from AI, so it cannot contain internal notes or PII.
3. **Release to SMS.** This happens only after research is committed and verified, and only when every consent gate passes. The release is one final write (`sms_info_request_id`, `sms_info_request_status=released`). The existing HubSpot workflow **FIG | Aircall SMS | Missing Quote Information (1949835438)** sends the message from +1 866-694-1514.
4. **Inbound reply.** The Aircall `message.received` webhook is authenticated and deduplicated, then queued. A worker then:
   - recognizes a reply to the quote-sent text and only creates a task for the deal owner (no AI, no deal edits)
   - applies STOP first: removes the customer from all future SMS (`sms_receiving_allowed`=false plus a permanent block in the service), suppresses their open requests, and adds an "SMS OPT-OUT" note to the contact record
   - matches the reply to exactly one open request
   - locks the deal and pauses reminders
   - sends Claude only the message text and field names
   - validates each value deterministically
   - re-reads the deal to catch edits made in the meantime
   - writes the accepted values and an audit record
5. **Route.** If everything is now present, the deal goes back to **Quote Requested** (the Quoting Agent's queue, never Quote Ready). Partial answers, questions, "don't know" replies, conflicts and ambiguous answers go to a HubSpot task for the deal owner.

```
Aircall ──HTTPS──▶ /webhooks/aircall/<secret>  (token check, dedupe, enqueue, 200)
                          │
                    SQLite queue (WAL) ──▶ worker ──▶ HubSpot (GuardedHubSpot: dry_run/sandbox/live)
                                              └────▶ Claude (structured output, schema validated)
research-sweep (cron) ──▶ queue ──▶ ResearchService ──▶ Outbound.release ──▶ HubSpot workflow 1949835438 ──▶ Aircall SMS
```

## Modules (`src/quote_recovery/`)

| Deliverable | Module |
|---|---|
| Aircall inbound event handler | `app.py` (FastAPI endpoint), `aircall.py` (parse/auth), `processor.py` |
| HubSpot integration module | `hubspot.py` (REST client with retries and rate-limit handling, fake CRM, dry-run/sandbox write guard) |
| AI extraction module | `extraction.py` (Claude `claude-opus-5-5`, JSON-schema output, server-side refusal fallback) |
| Property mapping configuration | `config/property_mapping.json` (verified against portal 4691183) |
| Validation and deal routing | `validation.py`, `routing.py`, `requirements.py` |
| Consent and opt-out handling | `consent.py` |
| Quote-sent heads-up text | `quote_notice.py` |
| Verbal consent on calls (Texts OK / No texts tags) | `call_in.py` |
| AI consent review of call recordings (Deepgram transcription + Claude) | `consent_review.py` |
| Deduplication and processing queue | `store.py` (event dedupe, jobs, leases, per-deal locks), `worker.py` |
| Research before asking | `research.py` |
| Outbound release + correlation | `outbound.py` |
| Operator CLI | `cli.py` |
| Automated tests | `tests/` (42 tests, including all 15 required scenarios) |
| Env template | `.env.example` |
| Dry-run demonstration | `scripts/dry_run_demo.py` → `docs/dry_run_demo_output.txt` |
| Production prerequisites | `docs/PRODUCTION_PREREQUISITES.md` |

## Run locally

```bash
cd quote-recovery
pip install -r requirements.txt
python -m pytest -q                      # 42 tests, no network
python scripts/dry_run_demo.py           # synthetic records, dry-run, nothing sent
```

## Safety model

| Mode | HubSpot writes | Notes/tasks | SMS |
|---|---|---|---|
| `dry_run` (default) | recorded locally only (`cli dry-run-writes`) | recorded only | never: the workflow is never released |
| `sandbox` | only deals/contacts in the allowlists | allowlisted deals only | only if the workflow is active, which it is not until you approve |
| `live` | yes | yes | yes (via the workflow) |

`live` refuses to start unless `QR_LIVE_MODE_APPROVED=true`, an approved consent form id, the HubSpot token and the Aircall webhook token are all set, and the approved number is +1 866-694-1514.

## Deployment

Do these in order. Steps marked **(approval)** need your explicit go-ahead.

1. **Host.** Any container platform with HTTPS ingress and a persistent volume (Fly.io, Render, Cloud Run with a mounted volume, ECS with EFS). Build the `Dockerfile` and run two processes from the same image:
   - web: `uvicorn quote_recovery.app:get_app --factory --host 0.0.0.0 --port 8080`
   - worker: `python -m quote_recovery.worker`

   Mount `/data` for `QR_DATABASE_PATH`. With more than one worker host, move `store.py` to Postgres. Every method is a short transaction, so only the driver changes.
2. **Secrets.** Load every value in `.env.example` from the platform's secrets manager. Never commit `.env`.
3. **HubSpot private app.** Create it with scopes `crm.objects.deals.read/write`, `crm.objects.contacts.read/write`, `crm.schemas.deals.read`, `crm.schemas.contacts.read`, and optionally `crm.objects.communications.read`. Run `python -m quote_recovery.cli check-schema`. Only the two proposed properties should be reported.
4. **Done 2026-12-13 (owner approved).** The two gate properties exist on deals in the "Custom information" group: `sms_info_request_id` (text) and `sms_info_request_status` (dropdown with the six values in `config/property_mapping.json`). The script skips properties that already exist.
5. **(approval)** Edit workflow 1949835438, but leave it **off**:
   - Enrollment: deal property `sms_info_request_status` is `Released to SMS workflow`. Turn on re-enrollment when `sms_info_request_id` changes.
   - Suppression and unenrollment: unenroll when `sms_info_request_status` is anything other than `released`.
   - Branch on the associated contact: `sms_receiving_allowed` = Yes. This is a second check; this service has already verified consent.
   - Action: Aircall SMS from +1 866-694-1514, with the existing message and the `[Missing Info Summary]` deal token.
   - Reminder (owner rule): goes out only if (a) the customer has not replied with the information and (b) the deal is still in the stage it was in when the first text went out. Build it as: delay, then an if/then branch where **SMS info request status is Released to SMS workflow** AND **Deal stage is any of** the four monitored stages, then send. Any other path ends.
     - (a) Any matched reply moves the status off released.
     - (b) `stage-watch` clears the status when the stage differs from the stage recorded at release. It catches moves between the four Need Info stages. The stage filter in the branch catches moves out of them instantly.
     - Also turn on unenrollment when the deal no longer meets the trigger.
   - **Send window (owner rule):** in the workflow settings, set execution to run only between **8:00 AM and 8:00 PM Eastern**, every day. That is a backstop. The service already holds each release until it is 8am-8pm Eastern **and** 8am-8pm at the property address, both now and at the 2-day reminder (`send_window.py`). The local zone comes from `purchasing_state` or the address. A state with two zones uses both, and with no usable state the service assumes any continental US zone, which works out to 11am-8pm Eastern.
6. **Aircall webhook.** Create it with URL `https://<host>/webhooks/aircall/<AIRCALL_WEBHOOK_PATH_SECRET>` and events `message.received`, `message.sent`, `call.ended`, `call.tagged` (the Texts OK / No texts tags). Set `AIRCALL_API_ID` / `AIRCALL_API_TOKEN` so the service can read calls and recordings and tag calls. Copy its token into `AIRCALL_WEBHOOK_TOKEN`. Run `cli aircall-check` to confirm the 866 number is visible to the API.
7. **Schedule jobs.** Run `python -m quote_recovery.cli research-sweep` every 30–60 minutes; the worker drains the queue. Run `python -m quote_recovery.cli stage-watch` every 15 minutes. It cancels reminders for deals whose stage changed after the first text; keep it well under the reminder delay.
8. **Sandbox test.** Set `QR_MODE=sandbox` with an internal test deal and contact (your own phone and consent) in the allowlists. Send synthetic texts to the 866 number. Review the output of `cli exceptions` and the audit table.
9. **Quote-sent text.** Deal property `quote_sent_sms_status` (dropdown: `released`, `not_eligible_for_sms`) was created 2026-12-13. Message #8 wording still needs approval. Build a new deal workflow, for example by cloning 1949835438:
   - Trigger: `quote_sent_sms_status` is `released` AND pipeline is New Business AND deal stage is Quote Sent. Re-enrollment off. Do not enroll existing records.
   - Action: Aircall "send SMS" from +1 866-694-1514 to the deal's contact, with message #8 in `docs/SMS_MESSAGES_FOR_REVIEW.md` and the contact first-name token (fallback "there").
   - Execution window 8:00 AM to 8:00 PM Eastern as a backstop. No delay, no reminder.
   - Schedule `python -m quote_recovery.cli quote-sent-sweep` every 15 minutes. It queues deals that entered Quote Sent in the last 24 hours; the worker runs the consent and send-window checks and sets the property.
10. **Verbal consent on calls.** Contact property `call_in_sms_consent` (dropdown: `yes`, `no`) and the Aircall call tags **Texts OK** (id 3186641) and **No texts** (id 3186640) were created 2026-12-13. An answered call is not consent: agents ask on the call, then either tag the call or set `call_in_sms_consent` on the contact in HubSpot. "No texts" removes the customer from all SMS, exactly like a STOP text. With `DEEPGRAM_API_KEY` set, the AI consent review transcribes untagged calls and tags them: see `docs/PRODUCTION_PREREQUISITES.md`.
11. **(approval)** Turn on workflow 1949835438, then set `QR_MODE=live` and `QR_LIVE_MODE_APPROVED=true`.
   - **Going forward only:** set `QR_GO_LIVE_CUTOFF` to the go-live moment. Live mode refuses to start without it. Deals **and** insured contacts created before that moment are never researched for SMS or texted, and the research sweep only searches deals created after it.
   - When HubSpot asks whether to enroll existing records that already meet the trigger, choose **No**. None should match, because only this service sets the trigger property.

## Operations

- `cli exceptions` is the human-review queue: unmatched or ambiguous senders, the 205 number, replies after closure, concurrent edits, exhausted retries.
- Audit trail: the `audit` table records deal, message id, property, old value, new value, evidence, source, review status, mode and timestamp. Message bodies are kept only in the `messages` table, for conversation context. Logs never contain bodies, and phone numbers and emails are redacted.
- To change what counts as "required", edit `required_for_quote` in `config/property_mapping.json`.
