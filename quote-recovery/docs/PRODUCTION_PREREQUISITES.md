# Production prerequisites and open items

Status as of 2026-12-12. Nothing has been written to HubSpot, no workflow was changed, and no SMS was sent. Discovery used read-only HubSpot API calls only.

## 1. HubSpot property mapping: verified

These were checked against live property definitions in portal 4691183.

| Logical field | Internal name | HubSpot type | Notes |
|---|---|---|---|
| address | `purchasing_address` | string | label "Flood Risk address" |
| property type | `property_type` | enum: Residential / Commercial / Condo | |
| occupancy | `property_type_primarysecondaryrental` | enum: Primary / Secondary / Rental | Also read from `occupancy` ("Residence Type"), whose values are mapped. **Two occupancy properties exist. Confirm which one is the source of truth.** |
| year built | `year_built` | **string** | written as a 4-digit string |
| square footage | `building_square_footgae` | number | The misspelled key is the live one. `square_footage` is labelled "(do not use)". |
| foundation type | `foundation_type` | **free-text string** | Existing values are inconsistent ("Crawl space", "Crawlspace", "Footing (per … record)"). **Confirm the canonical values in the mapping.** |
| construction type | `construction_type` | free-text string | not required by default |
| floors | `number_of_stories` | number | See decision D2. |
| effective date | `effective_date` | **string** | Existing values mix `2026-12-15` and `12/22/2026`. This service writes `YYYY-MM-DD` and sets `effective_date_assumed=false`. |
| flood zone | `flood_zone` (enum) + `femafloodzone` | | research only, never requested by SMS |
| `missing_information` | | multi-select | API values such as `square_footage` and `number_of_floors` are **not** the labels |
| `missing_information_summary` | | string | |
| `missing_info_owner` | | enum `insured` / `agency_research` / `carrier` / `lender` | |
| `blocked_reason` | | enum, including `missing_insured_info` | |
| `data_last_researched` | | date | |
| contact consent | `sms_receiving_allowed` | enum "true" / "false" | |
| opt-out signals | `sakari_opt_out`, `salesmsg_opt_out_date`, `salesmsg_opt_in_status=Unsubscribed` | | Any one of these blocks SMS |
| Stage IDs | 51423834, 231993213, 1457083701, 1457083702 | | Excluded: 51428203 (New Risk Verification), 51428204/51428205 (closed). Renewals live in other pipelines and are also excluded by `dealtype=existingbusiness`. |

## 2. New properties required (approval needed)

| Property | Why |
|---|---|
| `sms_info_request_id` (string) | The unique research run id that releases one specific request. This is what blocks stale or duplicate sends. |
| `sms_info_request_status` (enum) | The workflow enrollment and unenrollment gate, the reminder pause, and suppression. |

No existing deal property fits. The only SMS fields belong to Salesmsg and Sakari. They are created by `scripts/create_proposed_properties.py --confirm`, which has **not** been run.

## 3. Unverified or blocked: must be resolved before live

1. **Aircall documentation and subscription.** The docs were read on 2026-12-12: the SMS overview, the webhook setup guide, and the Message events and Message overview sections of the API reference. Results:
   - **Verified:** the payload shape is `{event, resource, timestamp, token, data}`, and `data` is the Message object (`id`, `direction`, `external_number`, `raw_digits`, `body`, `number.digits`, `contact`). The parser matches this. It also accepts the proxy-mode callback form (`event_name`, `raw_digits`).
   - **Verified:** authentication is the per-webhook `token` in the body. Aircall documents no HMAC signature. The handler checks the token and also requires a secret path segment.
   - **Verified:** webhooks are registered with `POST /v1/webhooks` and an `events` list (`message.received`, `message.sent`). The response returns the token to store as `AIRCALL_WEBHOOK_TOKEN`.
   - **Plan question (open):** direct Messaging API access needs the Aircall **Professional** plan. Access through an integration works on any plan. This service only *receives* webhooks, and the HubSpot workflow does the sending, so check with Aircall whether `message.*` webhook events are available on your current plan. **No subscription change has been made.**
   - **Mode warning:** do **not** put the 866 number into "full control / proxy" mode. That mode removes the number from the Aircall app and the HubSpot integration. Use the standard webhook (native mode).
   - **Compliance:** US toll-free numbers must complete toll-free verification before automated SMS, or carriers block the messages. Confirm the 866 number is verified.
   - **Still open:** whether Aircall handles STOP on the 866 number itself. The service suppresses on STOP either way.
   - **Next step:** send one test SMS to the 866 number with the webhook pointed at the dry-run service, and confirm a real payload matches.
2. **HubSpot-logged SMS fallback.** If direct webhooks are not available, the fallback is reading SMS communications that the Aircall integration logs in HubSpot. The connected HubSpot tool cannot query that object type, so it is unconfirmed whether inbound texts are logged, with which direction field, and associated to which deal. `HubSpotREST.search_sms_communications()` is included for that check and needs the `crm.objects.communications.read` scope.
3. **Consent evidence.** Verification assumes HubSpot property history records the form submission as `sourceType=FORM` with `sourceId` set to the form GUID, for both `sms_receiving_allowed` and `phone`. Confirm this on one real test submission. Then set `QR_APPROVED_CONSENT_FORM_IDS` to the approved quote form GUID(s). **While this is empty, nothing is ever sent.**
4. **Restricted / sold-book accounts. Resolved 2026-12-13.** The service applies only to the New Business pipeline (21474972), so sold-book accounts are out of scope. Renewals (`dealtype=existingbusiness`), closed deals and New Risk Verification stay excluded. `QR_EXCLUSION_PROPERTY_RULES` and `QR_EXCLUDED_OWNER_IDS` stay available as optional extras.
5. **Workflow 1949835438.** No connected tool can read workflow definitions, so its current enrollment trigger, reminder steps and personalization token were not inspected. Its configuration must be changed as described in README step 5. It stays **disabled**.
6. **Insured association.** If a deal has more than one contact, the service needs an association label for "insured" (`QR_INSURED_ASSOCIATION_TYPE_IDS`). Otherwise it will not text. Contacts whose `are_you_a_` is Realtor, Lender or Insurance Agent are never texted.

## 4. Permissions needed

- HubSpot private-app token with the scopes listed in the README. This environment has no token, so `check-schema` has only been run through the MCP connector.
- Aircall API id/token (read-only check) and a webhook token.
- `ANTHROPIC_API_KEY` for production extraction. The demo and tests use a scripted extractor and make no API calls.
- Your approval before enabling FEMA or research-agent providers, because they send the risk address to outside services.

## 5. Decisions for you

- **D1. Which fields are "required"?** The existing Quoting Agent (deal-sweep) treats only name/contact, address, property type and effective date as blocking. It quotes with portal defaults for building details. Your new "Need Info: Missing Building Info" stage and your examples suggest building details should now be requested. The default `required_for_quote` includes year built, square footage, foundation and floors. Construction type is excluded. Edit the list to change this.
- **D2. Number of stories.** The Quoting Agent puts stories in its note and does not write `number_of_stories`. This service writes it when the customer states it, because otherwise the field could never be marked resolved. Set `writable_from_sms=false` and drop it from `required_for_quote` to keep the old behaviour.
- **D3. `missing_information_summary`.** Its description says it is a producer-facing board-card line. Some current values contain internal notes, for example one listing a possible additional named insured. This service overwrites it with customer-safe text when it releases a request, and only text it wrote is ever sent. Confirm this change of purpose is acceptable.
- **D4. Stage on release.** By default a deal keeps its stage when released. `QR_MOVE_TO_NEED_INFO_STAGE_ON_RELEASE=true` moves Quote Requested deals to "Need Additional Information" instead.
- **D5. Quoting Agent trigger.** A completed deal is moved to Quote Requested, and the scheduled sweep picks it up. The sweep only looks at deals that entered that stage this calendar month, which re-entry satisfies. If you want an immediate run, set `QR_QUOTING_AGENT_TRIGGER_URL`.

## 6. Known limitations

- HubSpot has no conditional (ETag) writes. Edits made in the meantime are detected by re-reading just before writing, which leaves a window of milliseconds. Per-deal locks stop this service from racing itself, but they cannot stop a human editing at the same moment.
- SQLite supports a single host. Use Postgres for more than one worker host.
- The approved first message (Option A) is 261 characters (2 SMS segments) with four missing items and a 6-letter first name, and 1 segment with one item. It must stay in plain GSM-7 characters.
- STOP is applied to the sender's number even when no request matches. The contact's `sms_receiving_allowed` is set to false for every contact found with that number, and each of those contacts gets an "SMS OPT-OUT" note (date and time, last 4 digits, Aircall message id, no message text). The service sends no STOP reply and does not offer re-subscribe by text.
- The service's block on the number is permanent. Other SMS tools in HubSpot only honor the opt-out if they check `sms_receiving_allowed` (or their own opt-out fields), so check that any other SMS workflow excludes contacts where it is false.

## Status update 2026-12-13

- **Gate properties created** (owner approved): `sms_info_request_id`, `sms_info_request_status`.
- **Sold-book exclusion:** not needed. Scope is the New Business pipeline only.
- **Consent (resolved, design changed):** reading `sms_receiving_allowed` history on live contacts showed `sourceId` is unique to each submission, not to each form. The original check matched on form ID, so it would have refused everyone. Consent is now verified by `sourceType=FORM` plus the exact checkbox wording (`approved_consent_labels` in `config/property_mapping.json`), plus a form-captured phone within 10 minutes that still matches. A simulation on four real history patterns passed three; the fourth was refused correctly (no phone). `QR_APPROVED_CONSENT_FORM_IDS` is now optional.
- **Consent wording note:** the checkbox also covers "occasional marketing communication". That covers these service texts too. Have your compliance contact confirm the wording, since this is your SMS consent.
- **Aircall:** 866-694-1514 is line id 713152 ("800 number"), open. There are two 205 lines, 205-451-4294 and 205-624-0191; both are excluded in code. The account has no webhooks yet. Create one at deployment (README step 6). The Aircall MCP connector needs the AI Assist package; the Composio Aircall connection works for read checks.
- **HubSpot forms scope:** the Composio HubSpot key lacks the `forms` scope, so form definitions were not listed. This is not needed now that consent is matched by wording.
- **D1–D5 accepted as defaults** (owner said proceed): building details required; stories writable from SMS; `missing_information_summary` becomes customer-safe text; stage unchanged on release; the scheduled sweep picks up completed deals.
- **Going forward only (owner, 2026-12-13):** no existing contacts or deals are enrolled. `QR_GO_LIVE_CUTOFF` is required in live mode. A deal must be created on or after the cutoff, and so must its insured contact. A new deal for a returning customer is therefore not texted either.
- **Send window (owner, 2026-12-13):** 8am-8pm Eastern and 8am-8pm in the zone of the property address (not the phone number). A held release becomes a delayed `release` job, and only the newest research run may release. Live mode refuses to start with the window disabled.

## Quote-sent text (added 2026-12-13)

- **Done 2026-12-13:** deal property `quote_sent_sms_status` (dropdown, values `released` and `not_eligible_for_sms`) created.
- **Message #8 approved 2026-12-13.**
- **Interim HubSpot-only version (owner request 2026-12-14):** until the service is hosted, the owner may run a plain HubSpot workflow that sends #8 when a New Business deal enters Quote Sent, with the consent and opt-out checks as workflow filters (see the chat setup: SMS receiving allowed = Yes or Call SMS consent = Yes, neither = No, no opt-out signals, deal "Are You A?" not Realtor / Lender / Insurance Agent, 866 number only). It cannot check the property's local time, consent history or a phone change after consent. **When the service goes live, turn that workflow off** (or set `QR_QUOTE_NOTICE_ENABLED=false`), or customers get the text twice.
- **Still needed:** a new HubSpot workflow that sends message #8. The service cannot create or read workflows (the workflows API returned 403), so you build it.
- Stage: Quote Sent is `51423832` (verified against the dealstage options). The sweep reads `hs_v2_date_entered_51423832`, HubSpot's standard "date entered stage" property.
- Same gates as the missing-info text: verified form consent, no opt-out or STOP, go-live cutoff, owner and exclusion rules, 8am-8pm Eastern and at the property address.
- A deal that has already moved past Quote Sent, or entered it more than 24 hours ago, is not texted. One text per deal, ever.
- Replies within 14 days (`QR_NOTICE_REPLY_WINDOW_DAYS`) create a task for the deal owner. If the same number also has a deal waiting on missing information, the reply goes to the exception queue instead of guessing.
- Turn it off with `QR_QUOTE_NOTICE_ENABLED=false`.

## Verbal consent on calls (added 2026-12-13, revised the same day)

- **Owner rule:** an answered call is **not** consent. Agents ask for consent on the call and record the answer.
- **Recording a yes:** tag the call **Texts OK** in Aircall (`QR_YES_TEXT_TAG`), or set the contact's `call_in_sms_consent` to yes in HubSpot. A tag on any Aircall call counts, inbound or outbound. The service then sets `call_in_sms_consent` = yes on every contact with that number and adds a "SMS CONSENT GIVEN ON A CALL" note with the call id. A tag on a call from someone not yet in HubSpot is kept and applied when they are first texted.
- **Recording a no:** tag the call **No texts** (`QR_NO_TEXT_TAG`) or set `call_in_sms_consent` to no. The tag blocks the number permanently, sets `sms_receiving_allowed` to false and `call_in_sms_consent` to no, and adds an "SMS OPT-OUT" note, the same as a STOP text. Both tags on one call count as no.
- **Checks on a yes set in HubSpot:** the latest history entry must be yes, recorded at or after the go-live cutoff, and the contact's phone must not have changed afterwards (consent belongs to the number it was given for).
- **Yes after an earlier opt-out:** the block stays and the call goes to the exception queue. Lift the block by hand after confirming.
- **Order of checks:** the website form consent is checked first; verbal consent is used only when that does not verify. An explicit `sms_receiving_allowed` = false, any opt-out field, a STOP or a "No texts" tag always wins.
- `sms_receiving_allowed` is never set to true from a call, because that checkbox wording includes marketing. Verbal consent covers the two quote texts only.
- **Transcripts:** checked 2026-12-13, Aircall refuses transcript requests on this plan, so the service relies on the tags and the contact field, not on what was said.
- **Done 2026-12-13:** contact property `call_in_sms_consent` (dropdown `yes`, `no`) and the Aircall tags Texts OK (id 3186641) and No texts (id 3186640) created.
- **Still needed:** `call.ended` / `call.tagged` on the Aircall webhook.
- **Compliance:** spoken consent is weaker evidence than the signed web form, and toll-free verification expects a documented opt-in method. A short script for agents ("Is it OK if we text you about your quote at this number?") makes the record consistent. Worth confirming with a compliance advisor.
- Turn it off with `QR_CALL_IN_CONSENT_ENABLED=false`.

## AI consent review of call recordings (added 2026-12-13, self-transcribed)

Aircall only gives transcripts to the API with its AI Assist add-on, so the service transcribes the recordings itself.

- **Needs:**
  - `AIRCALL_API_ID` / `AIRCALL_API_TOKEN` (to read the call and its recording link, and to tag the call).
  - `call.ended` on the Aircall webhook.
  - A speech-to-text account. Built for **Deepgram** (`DEEPGRAM_API_KEY`). No key, no transcription: agents tag calls by hand as before.
  - Call recording on the lines agents use. 205-451-4294 already records.
- **Flow:**
  1. A call ends. If it was answered and the agent did not tag it, the review is scheduled 3 minutes later (`QR_CONSENT_REVIEW_DELAY_SECONDS`), so the recording is ready.
  2. The service reads the call from Aircall and checks it is worth transcribing (see below).
  3. Deepgram fetches the recording from Aircall's short-lived link and returns the words by speaker, with timestamps. The request carries `mip_opt_out=true`, so Deepgram does not keep the audio for model training. Deepgram says opted-out data is kept only as long as needed to process the request.
  4. Claude reads the transcript and works out which speaker is the agent. It reports whether the agent asked about texting and what the customer answered, quoting the customer word for word.
  5. The code checks the quote is in the customer's lines, after the agent's question.
  6. The call is tagged **Texts OK** or **No texts**, and the contact is updated exactly as for an agent's tag. The contact note includes the customer's words and the time in the recording (for example "at 1:38"), so anyone can listen and confirm.
- **Which calls are transcribed:** answered, 20 seconds or longer (`QR_CONSENT_REVIEW_MIN_SECONDS`), at or after the go-live cutoff, and not already tagged. The number must also have no consent answer on file and no opt-out. Each call is transcribed at most once.
- **What is not consent:**
  - the agent's own "yes"
  - a yes to another question, or a yes before the question
  - an uncertain answer, or a quote that cannot be found in the transcript
  - any call where it cannot tell which speaker is the agent

  These go to the exception queue ("consent_unclear") for a person to listen to and tag. Calls where nobody asked get nothing.
- **A clear "no" anywhere in the call** is tagged No texts (same as STOP).
- **An agent's tag always wins**: if the call already has Texts OK or No texts, nothing is transcribed.
- **Data:**
  - The recording goes to Deepgram. Approved by the owner on 2026-12-13; the account and API key are still to be set up.
  - Only the transcript text goes to Claude, with runs of 7+ digits masked. No names, deal data or phone numbers are added.
  - Transcripts and audio are not stored or logged. Only the short customer quote goes into the contact note.
- **Modes:**
  - dry_run: no audio is sent anywhere and no call is tagged (recorded as a dry run).
  - sandbox: only calls with allowlisted test contacts.
  - live: all eligible calls.
- **Cost:** Deepgram bills per audio minute. At roughly 200 leads a month, the call volume is small; check current pricing on their site.
- **Tested 2026-12-13** on a fake two-voice recording made with text-to-speech (no real calls):
  - Deepgram split the agent and customer correctly, with timestamps.
  - The consent check returned "yes" with the note "at 0:27 in the recording".
  - When the wrong speaker was named as the agent, it went to review instead.
  - The Claude step itself was not run live, because no Anthropic key is in the test environment. Run one sandbox call once hosted.
- **Aircall transcripts instead:** if AI Assist is ever added, set `QR_TRANSCRIPTION_SOURCE=aircall`, add `transcription.created` to the webhook, and the same review runs on Aircall's transcripts, with no audio sent to Deepgram.
- Turn it off with `QR_CONSENT_REVIEW_ENABLED=false`.
