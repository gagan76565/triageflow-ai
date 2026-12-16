# TriageFlow AI

**A support inbox that explains its recommendations.** Turn a message into a suggested category, impact level and team; surface related reports; and give a human the final say. Flask, scikit-learn, SQLAlchemy and a local stylesheet. No LLM subscription or third-party API needed to run it.

**Current hosted app (prior release):** https://triageflow-ai.onrender.com. This branch is a proposed upgrade, not a production deployment.

## Two-minute demo

1. Select **Production outage**. The impact rule highlights “dashboard is down,” and the result includes related fictional reports. Open the category alternatives.
2. Try **Ambiguous message**. TriageFlow still suggests a category, but explicitly asks for human review instead of presenting the score as certainty.
3. Open **Queue**, pick **Overdue**, and inspect a fictional ticket. In the private workspace a reviewer can correct routing, change status, and add a decision note next to the original recommendation.

## Screenshots

Captured from this branch using fictional tickets only.

| Intake | Routing evidence | Support queue | Private review |
| --- | --- | --- | --- |
| ![Intake dashboard](docs/screenshots/intake.webp) | ![Evidence and related reports](docs/screenshots/evidence.webp) | ![Queue and deadline filters](docs/screenshots/queue.webp) | ![Recorded human resolution](docs/screenshots/decision.webp) |

## What changed

- **Decision support:** A reproducible local word + character TF-IDF classifier with logistic regression. The UI separates the top category score, positive word signals, score margin, an impact rule, and the team suggestion. Scores aren't calibrated. Suggestions do not contact customers, merge tickets, or dispatch alerts.
- **Practical queue:** Search, urgency/team/status filters, a review queue, oldest-first ordering within urgency, pagination, and elapsed resolution targets of 1/4/24/72 hours for Critical/High/Medium/Low. Related reports are lexical matches over the newest 150 tickets, not confirmed duplicates.
- **Human review and audit:** Category, urgency, team, and status can be corrected. The original AI recommendation and subsequent changes are recorded separately. The workspace owner can confirm with a note, start work, resolve or reopen. The stored review is not automatically used as model training.
- **Two isolated modes:** The default public demo uses an in-memory database with six fictional tickets. It never opens the configured workspace database and never saves visitor input. Real CRUD, CSV import and export are private. Workspace mode requires sign-in with a passphrase hash, stable secret, and CSRF protection. The Sheets endpoint remains a separate authenticated, idempotent intake path.
- **Frontend:** Responsive inbox, readable evidence, urgency labels, and CSS-only micro-animations that respect reduced motion. No CDN, runtime frontend install or JavaScript required for the core workflow.

## Results and limits

Run from the repository root:

```bash
python benchmarks/evaluate.py
```

| Model | Accuracy | Macro F1 | Cases that clear the category review gate |
| --- | ---: | ---: | ---: |
| Word-only baseline, recreated from the previous training recipe | 19/36 (52.8%) | 0.560 | 1/36 |
| Word + character model | 23/36 (63.9%) | 0.654 | 3/36 |

The 36 hand-labeled synthetic examples cover six categories, are separate from the training CSV, and are checked for exact training duplicates. This is **not** an independently labeled benchmark, calibrated accuracy, or an estimate of performance on a real support queue. The category gate sends **33/36** synthetic examples for review, and critical impact is a separate review trigger. Several cases still confuse how-to, feature request, and account access. Use this release to demonstrate evidence and exception handling, not unattended routing. Next validation step: label consented, de-identified tickets with two reviewers; report class-wise precision/recall and coverage versus review thresholds before considering automation.

## Run locally

Use Python 3.12 and a virtual environment. Install with `python -m pip install -r requirements.txt`, run `python run.py`, and open http://127.0.0.1:5000. The default demo needs no secrets or paid services. Tests: `python -m unittest discover -s tests -v`.

### Private workspace

Set these environment variables before starting (see [.env.example](.env.example) for names; load the variables with your shell or host settings):

- `TRIAGEFLOW_MODE=workspace`
- `SECRET_KEY`: generate a stable random value of at least 32 characters with `python -c "import secrets; print(secrets.token_hex(32))"`.
- `TRIAGEFLOW_OWNER_HASH`: generate a passphrase hash with `python -c "from getpass import getpass; from werkzeug.security import generate_password_hash; print(generate_password_hash(getpass('Owner passphrase: ')))"`. Store the hash, not the passphrase.
- `DATABASE_URL`: use durable PostgreSQL if deploying a real workspace. SQLite is suitable for local testing, not durable hosting on ephemeral storage.
- `TRIAGEFLOW_HTTPS_ONLY=1`: set behind HTTPS (automatic on Render). Do not enable it for local plain HTTP.
- `TRIAGEFLOW_WEBHOOK_TOKEN`: set a separate random token only if Sheets intake is needed.

The sign-in uses one owner account, not multi-user roles, and protects real tickets from anonymous visitors. Before using sensitive support data, arrange retention, backups, monitoring, and an appropriate access policy for your team. This is not an enterprise helpdesk.

### CSV and Google Sheets

Sign in and open **Bulk import** for UTF-8 CSV analysis (500 rows or 2 MB). A bounded export is available; spreadsheet formula prefixes in ticket text are written as literal content. CSV exact-duplicate skipping is optional.

For Google Forms, copy [the Apps Script](integrations/google_apps_script.gs) into the response spreadsheet, then set `TRIAGEFLOW_API_URL`, `TRIAGEFLOW_WEBHOOK_TOKEN`, and optionally `TICKET_TEXT_COLUMN` in Script Properties. Set an installable **On form submit** spreadsheet trigger. The webhook path is `/api/integrations/google-sheets/tickets`; it expects the `X-Webhook-Token` header and JSON with string fields `source_id`, `email`, and optional `source_name`. Valid retries return the original ticket ID. No Google account or real sheet was changed by this upgrade.

### Release guard

**The public demo is the default for this portfolio release.** Visitors can try a new category on a recommendation or sample ticket and see its suggested team. These previews run in the browser only and never write to either database. An authenticated workspace owner can save category changes to the audit trail. On a host with an existing real workspace, stage a backup and set the workspace variables before switching. Leaving the defaults launches the isolated synthetic demo: legacy data is not deleted, but it won't be displayed or ingested. The workspace adds a `ticket_event` table alongside existing tickets; old tickets don't gain fabricated history.

For a standalone free Render preview: deploy this branch with `pip install -r requirements.txt`, start `gunicorn run:app --workers 1 --threads 4 --timeout 120`, use `/healthz`, and leave workspace secrets unset.

**Author:** [Gagan](https://github.com/gagan76565).
