# Acaview

Watches a student's grades and attendance in the Focus student information system (through a parent
account) and sends an alert whenever something gets worse.

## What triggers an alert

| Event | When |
|---|---|
| Missing | An assignment becomes marked missing (`M`) |
| Low score | A new or changed score is below `LOW_SCORE` (default 70%) |
| Late | An assignment becomes flagged late |
| Grade drop | A class's letter grade goes down, or its percent falls below `GRADE_FLOOR` |
| Absence / tardy | A class's unexcused-absence or tardy count goes up |

The first run only records a baseline, so you won't get alerts for old history.

## Setup

```sh
pip install -r requirements.txt
python -m playwright install chromium
cp .env.example .env    # then fill it in
python -m acaview --summary   # check the login works and see current grades
python -m acaview             # first run = baseline
```

Then schedule `python -m acaview` to run every hour or two (Task Scheduler, cron, etc.).

## Notifications

`acaview/notify.py` has a single `send(events)` function. Put your notification API call there,
or set `NOTIFY_WEBHOOK_URL` to receive the events as a JSON POST.

## How it works

Focus signs each background request with a one-time key, so the scraper can't call the JSON
endpoints directly. It drives a headless Chromium instead: it logs in (and reuses the saved session
between runs), reads the class list from the portal page, opens each class's gradebook page,
and captures the `getGradebookGrid` JSON that page loads. Each run is compared with the last one
saved in `data/state.json`.

## Privacy

`.env` and `data/` hold the password, the login session and the student's grades. They are
gitignored. Keep them that way.
