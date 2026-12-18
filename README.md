# Wedding Planner Memory Agent

A Telegram-first memory agent for Indian wedding planners. Customers talk to the bot. The agent stores promises, constraints and changes in Hindsight, bookings and facts in SQLite, and flags conflicts. The planner approves every fix on the dashboard.

## Run it (Docker, one command)

```bash
cp .env.example .env        # fill in TELEGRAM_BOT_TOKEN, BOT_USERNAME, GROQ_API_KEY
docker compose up --build
```

| Service | URL |
|---|---|
| Planner dashboard (React) | http://localhost:5173 |
| Planner API (FastAPI docs) | http://localhost:8000/docs |
| Hindsight API / memory UI | http://localhost:8888 / http://localhost:9999 |

On first start the API loads the demo data: the Reddy and Sharma weddings. Their invite links are printed in the `api` logs.

## Run it locally (without Docker)

```bash
pip install -r requirements.txt
python -m db.seed                      # resets wedding.db and prints invite links
uvicorn api.main:app --port 8000       # planner API
cd frontend && npm install && npm run dev   # dashboard on :5173
python -m bot.telegram_bot             # Telegram bot
pytest                                 # tests
```

## How it is built

| Folder | What it does |
|---|---|
| `bot/`, `agent/` | Telegram handlers, message classifier, fact extraction, Hindsight memory, drafts, wrap-up |
| `db/` | SQLModel tables, booking service with a DB-level slot lock, fact dedup and change detection, seed data |
| `conflicts/` | Rule-based conflict checks and priority score (`engine.py`); planner approve/reject actions (`actions.py`) |
| `api/` | FastAPI layer the dashboard calls |
| `frontend/` | React dashboard: top 3 priorities, pending approvals, change log, "What the agent knows" with sources |
| `shared/` | Contracts between the two halves, and config |

### Guarantees in the database layer
- **No double booking.** A partial unique index on `bookings(resource_id, date, slot)` covers pending and confirmed rows. A second request for the same slot is saved as `waitlisted` and gets the 2 nearest free alternatives.
- **No duplicate facts.** Each fact is normalised to (entity, attribute, value) and hashed. A partial unique index on `(wedding_id, hash)` covers live facts.
- **Changes keep history.** A new value for `guest_count`, `venue`, `budget`, `date` or `menu` supersedes the old row (`superseded_by`) and re-runs the conflict checks.
- **Conflicts the engine detects:** venue capacity exceeded, caterer plates short, over-ordering, a vendor booked by two weddings on the same day, and an invoice that breaks a stored promise or constraint. Score = impact × 100 / days to the event.
- **Human control.** Only `conflicts/actions.py` confirms bookings or applies a fix, and only when the planner clicks Approve.

## Tests

`pytest` runs `tests/` only: slot clashes, duplicate facts, change detection with capacity and catering conflicts, isolation between weddings, drafts, reminders, wrap-up, and the LangGraph agent routing. Groq, Hindsight and Telegram are faked, so no keys are needed.
