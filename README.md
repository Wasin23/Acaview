# Acaview

Watches a student's grades and attendance in the Focus student information system (through a parent
account) and sends an alert whenever something gets worse. Runs as a Vercel cron job.

## What triggers an alert

| Event | When |
|---|---|
| Missing | An assignment becomes marked missing (`M`) |
| Low score | A new or changed score is below `LOW_SCORE` (default 70%) |
| Late | An assignment becomes flagged late |
| Grade drop | A class's letter grade goes down, or its percent falls below `GRADE_FLOOR` |
| Absence / tardy | A class's unexcused-absence or tardy count goes up |

The first run only records a baseline, so you won't get alerts for old history.

## Deploy on Vercel

1. Import this repo into Vercel (no framework, no build command needed).
2. **Storage:** add Upstash Redis from the Vercel Marketplace (Storage tab) and connect it to the
   project. That sets `KV_REST_API_URL` / `KV_REST_API_TOKEN` automatically.
3. **Environment variables** (Settings → Environment Variables):
   - `FOCUS_URL`, `FOCUS_USERNAME`, `FOCUS_PASSWORD`
   - `CRON_SECRET`: any long random string. Vercel Cron sends it automatically; anyone else gets 401.
   - Optional: `STUDENT_NAME`, `LOW_SCORE`, `GRADE_FLOOR`, `NOTIFY_WEBHOOK_URL`
4. Deploy. The cron in `vercel.json` calls `/api/check` hourly from 7am to 9pm US Eastern
   (`0 0-2,12-23 * * *` in UTC). Nothing is lost overnight: the morning run catches up.

Manual test (doesn't notify or save):

```sh
curl -H "Authorization: Bearer $CRON_SECRET" "https://<your-app>.vercel.app/api/check?dry_run=1"
```

The response only contains counts. Grade details are never written to the response or to Vercel's logs.

## Notifications

`acaview/notify.py` has a single `send(events)` function. Put your notification API call there,
or set `NOTIFY_WEBHOOK_URL` to receive the events as a JSON POST. If sending fails, the snapshot
isn't saved, so the same alerts are retried on the next run.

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
