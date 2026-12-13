# Hosting the quote recovery service on Render

**Why Render:** you run it from a website. There are no servers to maintain, HTTPS is automatic, secrets go in a dashboard form, and it deploys from your GitHub repo. The whole service is one Render "web service" with a small persistent disk. The webhook, the job worker and the scheduled sweeps all run in that one process (`python -m quote_recovery.serve`), so no separate cron jobs are needed.

**Cost (render.com/pricing, checked 2026-12-13):** about **$7.25 a month**.

- Hobby workspace: $0.
- The $7/month instance (0.5 CPU, 512 MB): plenty for about 200 leads a month.
- 1 GB disk at $0.25 per GB per month.
- Bandwidth: 5 GB a month is included, far more than this uses.

The free instance will not work: it sleeps when idle and has no disk. If the blueprint rejects the plan name `starter`, pick the $7 instance in the dashboard.

**What it does on its own once running:**

| Every | Job |
|---|---|
| on each Aircall event | webhook queues the job (texts, call ended, call tagged) |
| 1 second | worker processes queued jobs |
| 10 min | `stage-watch` (cancels reminders when the stage changed) |
| 15 min | `quote-sent-sweep` (queues the quote-sent text) |
| 30 min | `research-sweep` (finds New Business deals missing quote info) |

The intervals can be changed with `QR_STAGE_WATCH_MINUTES`, `QR_QUOTE_SENT_SWEEP_MINUTES` and `QR_RESEARCH_SWEEP_MINUTES`.

---

## Step 1. Gather the keys (about 20 minutes)

Keep each key in a password manager until step 3. Never paste keys into chat or email.

| Setting | Where to get it |
|---|---|
| `HUBSPOT_ACCESS_TOKEN` | HubSpot > Settings > Integrations > Private Apps > Create. Name it "Quote recovery". Scopes: `crm.objects.deals.read`, `crm.objects.deals.write`, `crm.objects.contacts.read`, `crm.objects.contacts.write`, `crm.schemas.deals.read`, `crm.schemas.contacts.read`. Copy the access token. |
| `AIRCALL_API_ID`, `AIRCALL_API_TOKEN` | Aircall Dashboard > Integrations & API > API keys > Generate. Copy both values; the token is shown once. |
| `ANTHROPIC_API_KEY` | console.anthropic.com > API Keys > Create key. It reads the customer replies and call transcripts. |
| `DEEPGRAM_API_KEY` | The new Deepgram key you created (console.deepgram.com > API Keys). |
| `AIRCALL_WEBHOOK_TOKEN` | Comes from Aircall in step 5. Leave it blank for now. |
| `AIRCALL_WEBHOOK_PATH_SECRET` | Render generates this for you. |

## Step 2. Create the Render account

1. Sign up at render.com, using "Sign in with GitHub".
2. When asked, let Render see the **insurance-sales-engine** repository only, not all repositories.

## Step 3. Create the service from the blueprint

The repo has a `render.yaml` at the top level that describes the whole service.

1. In Render, click **New > Blueprint**.
2. Pick the **insurance-sales-engine** repo.
   - For the branch, choose **claude/zealous-darwin-v02etb**. The code lives there until it is merged into `main`.
3. Render shows one service, **fig-quote-recovery**, and asks for the settings marked secret. Paste in the keys from step 1.
   - Leave `AIRCALL_WEBHOOK_TOKEN`, `QR_GO_LIVE_CUTOFF` and the two allowlists blank for now.
   - `QR_REVIEW_TASK_OWNER_ID` is the HubSpot user who gets review tasks. It can stay blank; tasks then go to the deal owner.
4. Click **Apply**. The first build takes a few minutes.

The service starts in **dry run**: it reads HubSpot but writes nothing and sends nothing.

## Step 4. Check it is running

1. In Render, open the service. Copy its address, for example `https://fig-quote-recovery.onrender.com`.
2. Open `https://<that address>/healthz` in a browser. It should show `{"ok":true,"mode":"dry_run"}`.
3. In Render, open the service's **Shell** tab and run:

   ```
   python -m quote_recovery.cli preflight
   python -m quote_recovery.cli check-schema
   python -m quote_recovery.cli aircall-check
   ```

   - `check-schema` should report no missing properties.
   - `aircall-check` should find the 866 number.

## Step 5. Connect the Aircall webhook

1. In Render, open **Environment** and copy the value of `AIRCALL_WEBHOOK_PATH_SECRET`.
2. In the Aircall Dashboard, go to Integrations & API > Webhooks > Add a webhook.
   - **URL:** `https://<your address>/webhooks/aircall/<AIRCALL_WEBHOOK_PATH_SECRET>`
   - **Events:** `message.received`, `message.sent`, `call.ended`, `call.tagged`.
3. Aircall shows a **token** for the webhook. Paste it into Render as `AIRCALL_WEBHOOK_TOKEN`, then save. Render restarts the service.

## Step 6. Sandbox test (your own phone only)

1. Create a test contact with **your** cell phone and consent, plus a test deal in the New Business pipeline.
2. In Render > Environment set:
   - `QR_MODE` = `sandbox`
   - `QR_TEST_DEAL_ALLOWLIST` = the test deal id
   - `QR_TEST_CONTACT_ALLOWLIST` = the test contact id
3. Turn on the HubSpot workflows (1949835438 and the quote-sent workflow). In sandbox mode only the allowlisted test records can be released to them.
4. Try each piece:
   - Move the test deal to Quote Sent. Within about 15 minutes you should get the quote-sent text, during the 8am–8pm send window.
   - Reply to a missing-info text with fake details and check the deal.
   - Call in from your phone, say yes when asked about texts, and check that the call gets tagged within about 5 minutes.
   - Text STOP and check that you are removed.
5. In the Shell, `python -m quote_recovery.cli exceptions` lists anything that needed a person.

## Step 7. Go live (your approval)

In Render > Environment set:

- `QR_MODE` = `live`
- `QR_LIVE_MODE_APPROVED` = `true`
- `QR_GO_LIVE_CUTOFF` = the go-live moment, for example `2026-12-15T13:00:00Z`. Deals and contacts created before it are never texted.
- Clear the two allowlists.

Save. The service refuses to start in live mode if anything required is missing, and the Render log says what.

---

## Day to day

- **Deploys:** auto-deploy is off, so nothing changes until you click **Manual Deploy**. The service restarts briefly during a deploy, and an Aircall event sent at that moment may be missed, so deploy outside business hours.
- **Logs:** Render > Logs. Phone numbers are masked, and message text is never logged.
- **Pause everything:** set `QR_MODE` = `dry_run` and save. Turning off the HubSpot workflows also stops all texts.
- **Data:** the SQLite database is on the Render disk at `/data`. Keep one instance only; a disk cannot be shared between instances.
