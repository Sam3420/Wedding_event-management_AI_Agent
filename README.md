# Wedding Planner Memory Agent

A Telegram agent for Indian wedding planners that remembers every family conversation.

Families and vendors message the bot. The agent remembers who said what, and when, in [Hindsight](https://github.com/vectorize-io/hindsight), and keeps bookings and numbers in SQLite. It flags problems on a dashboard, where the planner approves every fix.

> **The database guarantees correctness. Hindsight memory is what lets the agent see the argument coming.**

**Watch the demo:** [![Wedding planner memory agent demo](https://img.youtube.com/vi/uemJiv8C3oY/maxresdefault.jpg)](https://youtu.be/uemJiv8C3oY) (YouTube)

**Read the full write-up:** [Detecting family arguments with Hindsight before the planner does](https://dev.to/samridhi/detecting-family-arguments-with-hindsight-before-the-planner-does-2dp9) (dev.to)

**Contents:** [What it solves](#what-it-solves) · [Architecture](#architecture) · [Getting started](#getting-started) · [How memory is used](#how-hindsight-memory-is-used) · [Budget features](#budget-features) · [Project structure](#project-structure) · [Tests](#tests)

---

## What it solves

| Problem | What goes wrong without memory | What the agent does |
|---|---|---|
| **Conflicting instructions** | The bride's mother says "fully vegetarian" in October; the groom's father asks for a non-veg counter in December. A stateless bot says "Sure, noted!" | Recalls the October message, warns the family, and flags a conflict for the planner, quoting who said it and when. |
| **Broken vendor promises** | The florist promised hydrangeas in a voice note; the invoice months later says lilies. | Checks each vendor message against that vendor's past promises and flags the mismatch. |
| **Competing priorities and budget** | Guest counts grow, wishlists are priced from quotes, and nobody knows what the family is willing to cut. | Prices changes and wishlists from real past bills, never cuts what the family called non-negotiable, and explains every change. |

## Architecture

![Architecture](docs/article/architecture.png)

1. **Telegram bot:** a family joins with an invite link and chats with the bot.
2. **LangGraph agent:** reads each message: an update, a question, a booking or a wishlist.
3. **SQLite:** stores the numbers (guest count, bookings, budget), checked by rules.
4. **Hindsight:** stores what people said. Each wedding has a private bank, and lessons from finished weddings go into a shared bank.
5. **React dashboard:** where the planner approves conflicts, bookings, budget plans and drafts. Nothing reaches a family without approval.

---

## Getting started

### Prerequisites
- [Docker Desktop](https://www.docker.com/products/docker-desktop/), running.
- A Telegram bot token from [@BotFather](https://t.me/BotFather).
- A [Groq](https://console.groq.com) API key.

### 1. Configure
```bash
git clone https://github.com/Sam3420/Wedding_event-management_AI_Agent.git
cd Wedding_event-management_AI_Agent
cp .env.example .env
```

Fill in `.env`:

| Key | Required | What it is |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | yes | Token from @BotFather |
| `BOT_USERNAME` | yes | Your bot's username, without the @ |
| `GROQ_API_KEY` | yes | Groq API key |
| `PLANNER_CHAT_ID` | no | Your own Telegram ID, so the planner can get reminders |
| `AGENT_MODEL`, `FAST_MODEL` | no | The Groq models to use |

### 2. Start
```bash
docker compose up --build
```

| Service | URL |
|---|---|
| Planner dashboard | http://localhost:5173 |
| Planner API (FastAPI docs) | http://localhost:8000/docs |
| Hindsight API / memory UI | http://localhost:8888 / http://localhost:9999 |

The first start loads three demo weddings: Reddy, Sharma and Iyer.

### 3. Try it from Telegram
Copy a wedding's invite link from the dashboard ("invite link" in its header) or from `docker compose logs api`. Open it on your phone and tap **Start**. Then try:

| Send | What happens |
|---|---|
| `We are now 280 guests` | Guest count updated; capacity and catering conflicts appear on the dashboard |
| `Please add a non-veg counter at the reception` | The bot warns that the bride's mother asked for a vegetarian menu; a conflict appears, marked "found from memory" |
| `What did the florist promise?` | Answered from memory, with the source and date |
| `Book Petal Studio on 19 Jan morning` | A pending booking for the planner to approve |

### Reset and stop
```bash
docker compose exec api python -m db.seed   # reset the demo data (prints new invite links)
docker compose down                         # stop
docker compose down -v                      # stop and delete all data
```

<details>
<summary><b>Run without Docker</b></summary>

Hindsight still runs in Docker. Set `HINDSIGHT_API_URL=http://localhost:8888` in `.env`, then run each line in its own terminal:

```bash
docker compose up -d hindsight
pip install -r requirements.txt && python -m db.seed && uvicorn api.main:app --port 8000
python -m bot.telegram_bot
cd frontend && npm install && npm run dev
```
</details>

---

## How Hindsight memory is used

Each wedding gets a private memory bank (`wedding-<id>`). Finished weddings feed a shared bank of lessons (`shared-lessons`), and the planner's price book lives in `planner-lessons`. All three Hindsight operations are used:

| Operation | When | What it gives the planner |
|---|---|---|
| **retain** | Every fact a family or vendor shares, and every conflict the agent flags (`agent/fact_service.py`, `agent/memory_check.py`) | A timeline of who said what, when, and where (chat, voice note, invoice). Facts wait in an outbox, so nothing is lost if Hindsight is busy. |
| **recall** | Answering questions, checking each new message, drafting replies, and before bookings (`agent/answers.py`, `agent/memory_check.py`, `agent/drafts.py`, `agent/graph.py`) | Answers that cite their source. An invoice for lilies caught against a hydrangea promise made months earlier. |
| **reflect** | Wrapping up a wedding (`agent/memory_service.wrap_up`) | General lessons ("Petal Studio substituted lilies despite a written promise"), keeping vendor names and dropping family names. Only then is the wedding's private bank deleted. |

**It improves over time.** When a later wedding books the same vendor, the planner sees "lesson from a past wedding" on the pending booking. That wedding's own memory could not have produced that warning.

**Isolation.** Bank ids come from code, never from the model, so one family's memory is never searched for another.

---

## Budget features

Numbers are always computed in code. Memory decides what may change, and the LLM only explains the result. Every ₹ figure in its text is checked against the computed numbers, and if one doesn't match, a template is used instead.

### Guest-count changes
A confirmed "we are now 280 guests" is priced in code (catering, invitations, rooms, hall upgrade), in `db/budget.py`. Categories the family called non-negotiable are never cut. Code then picks the smallest set of cuts, and the LLM writes an explanation of at most 80 words that cites who said what. The proposal waits for the planner's approval.

<details>
<summary>What memory contributes</summary>

| Memory | Stored | Used when |
|---|---|---|
| Budget priorities ("food is non-negotiable") | Wedding bank + `budget_priority` facts | A guest change or a "where can we save?" request |
| Add-ons and who asked for them (LED wall, Arjun, 10 Sep) | Wedding bank + `budget_items` | A cut touches that item, so it needs that person's OK |
| Tentative guest counts ("maybe 300") | Stored as a request only | Shown on the budget card; the guest count doesn't change |
| Lessons from past weddings (logistics runs ~32% over after a late change) | `planner-lessons` | One line on each proposal and in Insights |
</details>

### Wishlist reality check
A couple's mood board ("fresh flower mandap, crystal chandeliers, a Goa shoot…") is priced from what each item actually cost at past weddings, then fitted to their budget with the fewest changes. The planner reviews and edits the plan, then approves it before it is sent.
- **Must-haves** are never changed. Nice-to-haves may be dropped; everything else may only be swapped for a cheaper look-alike.
- **Every swap** cites evidence from a past wedding.
- **A wish with no price-book match** is shown as "needs a quote" and left out of the total.
- **Each wrap-up adds** the wedding's final bills to the price book, so the next estimate is sharper.

<details>
<summary>What memory contributes</summary>

| Memory | Stored | Used for |
|---|---|---|
| What each item actually cost (21 items, 6 past weddings) | `price_observations` + `planner-lessons` | The estimate: median of past bills, × guests for per-guest items |
| Cheaper look-alikes that worked | `lookalikes` + `planner-lessons` | The swaps, each cited as evidence |
| The client's must-haves and nice-to-haves | Wedding bank + `wish_priority` facts | Which items the plan may touch |
| Quotes run ~8% below final bills; keep a 5% reserve | `planner-lessons`, `planner_settings` | Why prices come from actual bills, and the reserve |
</details>

---

## Project structure

| Folder | What it does |
|---|---|
| `bot/` | Telegram handlers |
| `agent/` | LangGraph agent, message classifier, fact extraction, Hindsight memory, memory checks, drafts, wrap-up |
| `db/` | SQLModel tables, bookings, facts, budget and reality-check services, seed data |
| `conflicts/` | Rule-based conflict checks and priority score (`engine.py`); approve and reject actions (`actions.py`) |
| `api/` | FastAPI layer the dashboard calls |
| `frontend/` | React dashboard: per-wedding tabs (Overview, Budget, Reality check, Memory) and the Insights price-book page |
| `shared/` | Contracts and config |

<details>
<summary><b>Guarantees in the database layer</b></summary>

- **No double booking.** A partial unique index on `bookings(resource_id, date, slot)` covers pending and confirmed rows. A second request for a taken slot is waitlisted and gets the 2 nearest free alternatives.
- **No duplicate facts.** Each fact is normalised to (entity, attribute, value) and hashed, with a unique index on live facts.
- **Changes keep history.** A new guest count, venue, budget, date or menu supersedes the old row and re-runs the conflict checks.
- **Conflicts detected:**
  - venue capacity exceeded;
  - caterer plates short;
  - over-ordering;
  - a vendor double-booked across weddings;
  - an invoice that breaks a stored promise.

  Score = impact × 100 / days to the event.
- **Human control.** Only `conflicts/actions.py` confirms bookings or applies a fix, and only when the planner clicks Approve.
</details>

## Tests

```bash
pytest                       # backend: slot clashes, duplicates, change detection, isolation, drafts, reminders, wrap-up, agent routing
cd frontend && npm test      # dashboard (Vitest)
```

Groq, Hindsight and Telegram are faked, so the tests need no API keys.
