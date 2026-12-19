# Wedding Planner Memory Agent

A Telegram-first memory agent for Indian wedding planners. Customers talk to the bot. The agent stores promises, constraints and changes in Hindsight, bookings and facts in SQLite, and flags conflicts. The planner approves every fix on the dashboard.

It tackles the three things that derail a wedding: **conflicting instructions** from different family members, **competing priorities** for the same money, and a **budget** built on optimism.

![Architecture](docs/article/architecture.png)

## Screenshots

**Planner dashboard:** top priorities, pending approvals, drafts and reminders.
![Planner dashboard](docs/article/dashboard-overview.png)

**What the agent knows:** every remembered fact, with who said it and when.
![Memory panel](docs/article/memory-panel.png)

**Wishlist reality check:** the budget gap, a plan that fits, locked must-haves and the evidence for each change.
![Reality check](docs/article/reality-check.png)

**Hindsight memory UI:** the shared lessons learned from past weddings.
![Hindsight lessons](docs/article/hindsight-lessons.png)

## Getting started (Docker)

**You need:** Docker Desktop running, a Telegram bot token from [@BotFather](https://t.me/BotFather), and a [Groq](https://console.groq.com) API key.

```bash
git clone https://github.com/Sam3420/Wedding_event-management_AI_Agent.git
cd Wedding_event-management_AI_Agent
cp .env.example .env        # fill in TELEGRAM_BOT_TOKEN, BOT_USERNAME, GROQ_API_KEY
docker compose up --build
```

Optional `.env` keys: `PLANNER_CHAT_ID` (your Telegram ID, for reminders to the planner), `AGENT_MODEL` and `FAST_MODEL` (Groq models to use).

| Service | URL |
|---|---|
| Planner dashboard (React) | http://localhost:5173 |
| Planner API (FastAPI docs) | http://localhost:8000/docs |
| Hindsight API / memory UI | http://localhost:8888 / http://localhost:9999 |

On first start the API loads the demo data: the Reddy, Sharma and Iyer weddings.

**Join as a family:** copy an invite link from the dashboard ("invite link" in a wedding's header) or from `docker compose logs api`. Open it on your phone, tap **Start**, then message the bot, for example `We are now 280 guests` or `What did the florist promise?`.

```bash
docker compose exec api python -m db.seed   # reset the demo data (prints new invite links)
docker compose down                         # stop
docker compose down -v                      # stop and delete all data
```

## Run it locally (without Docker)

```bash
docker compose up -d hindsight         # Hindsight still runs in Docker
# in .env: HINDSIGHT_API_URL=http://localhost:8888
pip install -r requirements.txt
python -m db.seed                      # resets wedding.db and prints invite links
uvicorn api.main:app --port 8000       # planner API
cd frontend && npm install && npm run dev   # dashboard on :5173
python -m bot.telegram_bot             # Telegram bot
pytest                                 # backend tests
cd frontend && npm test                # dashboard tests
```

## How Hindsight memory is used

> The database guarantees correctness; Hindsight memory is what makes the agent smart.

Each wedding gets its own private memory bank (`wedding-<id>`), and completed weddings feed one shared bank of lessons (`shared-lessons`). All three Hindsight operations are used:

| Operation | When | What it does for the planner |
|---|---|---|
| **retain** | Every fact a customer or vendor tells the agent, and every conflict the agent flags (`agent/fact_service.py`, `agent/memory_check.py`) | Builds a timeline of who said what, when and where (chat, voice note, invoice). Facts are queued in an outbox, so nothing is lost if Hindsight is busy. |
| **recall** | Answering a family's question, checking each new message against memory, drafting messages, and before a booking (`agent/answers.py`, `agent/memory_check.py`, `agent/drafts.py`, `agent/graph.py`) | "What did the florist promise?" is answered with the source and date. A florist invoice listing lilies is caught against a promise made months earlier in a voice note. |
| **reflect** | Wrapping up a wedding (`agent/memory_service.wrap_up`) | Turns one wedding's memory into general lessons ("Petal Studio substituted lilies despite a written promise"), keeping vendor names and removing family names. Only then is the wedding's private bank deleted. |

**How the agent improves over time:** lessons from wrapped-up weddings are recalled when a later wedding books the same vendor. The planner sees "Past planning lesson: …" on the pending booking, a warning that wedding's own memory could not have produced.

**Decisions made from memory, not rules:**
- **Broken promises:** a vendor message or invoice that contradicts what that vendor promised.
- **Conflicting family instructions:** one relative asks for something another ruled out.
- **Answers with sources:** replies quote who said it, and when.

Everything memory finds lands on the dashboard for the planner to approve; nothing is sent without approval.

## How memory drives the budget

Numbers are always computed in code (`db/budget.py`, ported from
`data/seed/budget/reference_math.py`). Memory decides what may be cut, and the LLM
only explains the result.

| Memory | Stored | Recalled when |
|---|---|---|
| Budget priorities ("food is non-negotiable", "decor can be simpler") | retained in the wedding's bank, mirrored as `budget_priority` facts with who said it and when | a guest-count change or a "where can we save?" request; non-negotiable categories are never cut |
| Add-ons and who asked for them (LED wall, Arjun, 10 Sep) | wedding bank + `budget_items` | a cut touches that item, so it needs that person's OK |
| Tentative guest counts ("maybe 300", or a cousin who can't confirm) | stored as a request only | shown on the budget card; the guest count never changes |
| Lessons from past weddings (logistics runs ~32% over after a late guest change) | `planner-lessons` bank (planner only, never in customer replies) | one line added to each proposal and the insights panel; computed from `past_weddings` if Hindsight is down |

Flow: a confirmed "we are now 280 guests" → code prices it (catering, invitations,
rooms, hall upgrade) → remembered priorities block categories → code picks the
smallest set of pre-priced cuts → the LLM writes ≤ 80 words citing who said what.
Every ₹ figure in that text is checked against the numbers code produced; an
invented one falls back to a template. The proposal stays pending until the
planner approves it on the dashboard.

### Wishlist reality check

A couple's mood board ("fresh flower mandap, crystal chandeliers, a Goa shoot…")
is priced from what each item **actually** cost at the planner's past weddings,
then fitted to their budget with the fewest changes. The Reality check tab shows
the gap, the proposed changes with evidence, and a client message the planner
edits and approves.

| Memory | Stored | Used for |
|---|---|---|
| What each item actually cost (21 items, 6 past weddings) | `price_observations` for exact numbers; one summary per item in `planner-lessons` | the estimate: median of past final bills, × guests for per-guest items |
| Cheaper look-alikes that worked ("fairy lights looked very close in photos") | `lookalikes` + `planner-lessons` | the swaps the plan may use, each cited as evidence |
| The client's must-haves and nice-to-haves, with who said them and when | the wedding's bank, mirrored as `wish_priority` facts | must-haves are never changed; nice-to-haves may be dropped; the rest only swapped |
| Quotes run ~8% below final bills; keep a 5% reserve | `planner-lessons`, `planner_settings` | why prices come from actuals, and the reserve |

The LLM only splits the message into wishes, picks a price-book item id for each
from a fixed list (after recalling `planner-lessons`), and writes the planner
summary and client draft. It never prices anything: every ₹ figure in its text
must appear in the numbers `db/reality.py` produced, or a template is used.
A wish with no price-book match is shown as "needs a quote" and left out of the total.

**It gets better with every wedding.** On wrap-up, each wish the wedding bought
with a recorded final bill (`POST /wishlist-items/{id}/actual`) becomes a new
`price_observations` row, and the item's updated summary is retained in
`planner-lessons`. The next couple's estimate uses it. The Insights page shows
the price book this builds.

## How it is built

| Folder | What it does |
|---|---|
| `bot/`, `agent/` | Telegram handlers, message classifier, fact extraction, Hindsight memory, drafts, wrap-up |
| `db/` | SQLModel tables, booking service with a DB-level slot lock, fact dedup and change detection, seed data |
| `conflicts/` | Rule-based conflict checks and priority score (`engine.py`); planner approve/reject actions (`actions.py`) |
| `api/` | FastAPI layer the dashboard calls |
| `frontend/` | React dashboard: per-wedding tabs (Overview, Budget, Reality check, Memory) and an Insights price-book page. `npm test` runs the Vitest suite |
| `shared/` | Contracts between the two halves, and config |

### Guarantees in the database layer
- **No double booking.** A partial unique index on `bookings(resource_id, date, slot)` covers pending and confirmed rows. A second request for the same slot is saved as `waitlisted` and gets the 2 nearest free alternatives.
- **No duplicate facts.** Each fact is normalised to (entity, attribute, value) and hashed. A partial unique index on `(wedding_id, hash)` covers live facts.
- **Changes keep history.** A new value for `guest_count`, `venue`, `budget`, `date` or `menu` supersedes the old row (`superseded_by`) and re-runs the conflict checks.
- **Conflicts the engine detects:** venue capacity exceeded, caterer plates short, over-ordering, a vendor booked by two weddings on the same day, and an invoice that breaks a stored promise or constraint. Score = impact × 100 / days to the event.
- **Human control.** Only `conflicts/actions.py` confirms bookings or applies a fix, and only when the planner clicks Approve.

## Tests

`pytest` runs `tests/` only: slot clashes, duplicate facts, change detection with capacity and catering conflicts, isolation between weddings, drafts, reminders, wrap-up, and the LangGraph agent routing. Groq, Hindsight and Telegram are faked, so no keys are needed.

`cd frontend && npm test` runs the dashboard tests (Vitest).
