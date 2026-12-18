# Acaview

Watches a student's grades and attendance in the Focus student information system (through a parent
account) and sends an alert whenever something gets worse. Runs as a Vercel cron job.

## Triggers

Open the app's root URL (for example `https://<app>.vercel.app/`) and enter the `CRON_SECRET` to see
every trigger, switch them on or off, and set their thresholds. Settings are stored in Redis, so no
redeploy is needed. The page can also run a check without sending anything and send a test alert.

Triggers are defined in `TRIGGERS` in `acaview/rules.py`. Add an entry there (plus its check in `diff()`)
and it appears on the page automatically.

Alerts are only for changes since the last check, never for old history.

## Deploy on Vercel

1. Import this repo into Vercel (no framework, no build command needed).
2. **Storage:** add Upstash Redis from the Vercel Marketplace (Storage tab) and connect it to the
   project. That sets `KV_REST_API_URL` / `KV_REST_API_TOKEN` automatically.
3. **Environment variables** (Settings → Environment Variables):
   - `FOCUS_URL`, `FOCUS_USERNAME`, `FOCUS_PASSWORD`
   - `CRON_SECRET`: any long random string. Vercel Cron sends it automatically; anyone else gets 401.
   - Optional: `STUDENT_NAME`, `NOTIFY_WEBHOOK_URL`, `TIMEZONE`
4. Deploy. The cron in `vercel.json` calls `/api/check` hourly from 7am to 9pm US Eastern
   (`0 0-2,12-23 * * *` in UTC). Nothing is lost overnight: the morning run catches up.

Manual test (doesn't notify or save):

```sh
curl -H "Authorization: Bearer $CRON_SECRET" "https://<your-app>.vercel.app/api/check?dry_run=1"
```

The response only contains counts. Grade details are never written to the response or to Vercel's logs.

## Claude connector (MCP)

The app is also an MCP server, so the Claude app can answer questions like "what is she missing in
English?". Set `MCP_TOKEN` (a long random string) in Vercel and redeploy, then in Claude go to
Settings → Connectors → Add custom connector and paste:

    https://<your-app>.vercel.app/mcp/<MCP_TOKEN>

Tools (read-only): `get_grades`, `get_assignments` (filter by class and status: missing, past_due,
low, ungraded, graded, late), `get_recent_alerts`. They read the hourly snapshot from Redis, or fresh data
with `live: true`. The token in the URL is the only access control, so treat that URL like a password.
Change `MCP_TOKEN` to revoke access.

### Text alerts through the connector

Anyone using the connector can sign up for texts. The server's instructions tell the agent to offer this
whenever someone asks "can I be notified about this?".

- `subscribe_notifications(phone, frequency, times)` texts a verification link to `/verify/<token>`. The
  page has a **Confirm** button (so link previews can't verify on their own). The link expires after 24
  hours, and at most 3 are sent to a number per day. Up to 10 subscribers.
- `frequency`: `immediate` (every hourly check that finds something), `daily` (default 6pm) or
  `twice_daily` (default 8am and 6pm). `times` sets custom hours. Change it any time with
  `update_notifications`, which can also pause.
- `notification_status`, `unsubscribe_notifications`. Replying STOP is detected and stops texts too.

Alerts are queued per subscriber and sent as one summary when a delivery time comes up. Subscribers get
the same alert types as configured on the settings page. `ALERT_TO` still gets every alert immediately.

## Notifications (Twilio SMS)

Set these in Vercel, then use **Send test text** on the settings page:

| Variable | Value |
|---|---|
| `TWILIO_ACCOUNT_SID` | `AC...` from the Twilio console |
| `TWILIO_AUTH_TOKEN` | from the Twilio console |
| `TWILIO_FROM` | your Twilio number, `+1XXXXXXXXXX` (or `TWILIO_MESSAGING_SERVICE_SID`, `MG...`) |
| `ALERT_TO` | number(s) to text, comma-separated, `+1XXXXXXXXXX` |

Each check sends one text with every new alert, split into several texts only if it's very long.
If sending fails, the snapshot isn't saved, so the same alerts are retried on the next check.
`NOTIFY_WEBHOOK_URL` can be set as well, to also receive alerts as a JSON POST.

## Run locally

```sh
pip install -r requirements.txt
cp .env.example .env          # fill it in
python -m acaview --summary   # check login and see current grades
python -m acaview --dry-run   # what would alert right now
```

Without Upstash variables, state is kept in `data/state.json`.

## How it works

Plain HTTP, no browser:

- Login is a form POST to the Focus root (`login=true&data=username=…&password=…`).
- The portal page embeds the class list as JSON (`"grades":{"rows":[…]}`): grade, attendance
  counts and a gradebook link per class.
- Each class's assignments come from `classes/FocusModule.class.php` (`getGradebookGrid`). That call
  needs a signed controller key, a `__token__`, and an `Authorization: Bearer <session_id>` header,
  all of which are embedded in the gradebook page's HTML, so the page is loaded first and they are
  extracted from it.

A full check of 7 classes takes about 8 seconds.

## Privacy

`.env` and `data/` hold the password and the student's grades. They are gitignored. Keep them that way.
