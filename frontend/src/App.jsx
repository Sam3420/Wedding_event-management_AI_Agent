import { useCallback, useEffect, useState } from "react";
import { get, post } from "./api.js";
import { BudgetCard, BudgetInsights } from "./budget.jsx";
import { PriceBook, RealityCheck } from "./reality.jsx";
import { ChangeLog, Drafts, Knowledge, Lessons, PendingBookings, Priorities, Reminders, VendorNote } from "./panels.jsx";

function CreateWedding({ onCreated }) {
  const [form, setForm] = useState({ name: "", date: "", venue: "", guest_count: "", budget: "" });
  const [link, setLink] = useState("");
  const [error, setError] = useState("");
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });

  async function submit(e) {
    e.preventDefault();
    setError("");
    try {
      const body = {
        name: form.name,
        date: form.date || null,
        venue: form.venue || null,
        guest_count: form.guest_count ? Number(form.guest_count) : null,
        budget: form.budget ? Number(form.budget) : null,
      };
      const res = await post("/weddings", body);
      setLink(res.invite_link);
      onCreated(res.wedding.id);
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <form className="create" onSubmit={submit}>
      <h3>New wedding</h3>
      <label>Name<input required value={form.name} onChange={set("name")} /></label>
      <label>Date<input type="date" value={form.date} onChange={set("date")} /></label>
      <label>Venue<input value={form.venue} onChange={set("venue")} /></label>
      <label>Guests<input type="number" min="0" value={form.guest_count} onChange={set("guest_count")} /></label>
      <label>Budget (₹)<input type="number" min="0" value={form.budget} onChange={set("budget")} /></label>
      <button type="submit">Create</button>
      {link && <p className="ok">Invite link: <a href={link}>{link}</a></p>}
      {error && <p className="err" role="alert">{error}</p>}
    </form>
  );
}

export default function App() {
  const [weddings, setWeddings] = useState([]);
  const [selected, setSelected] = useState(null);
  const [data, setData] = useState({ conflicts: [], bookings: [], facts: [], changes: [], drafts: [], reminders: [], budget: null });
  const [insights, setInsights] = useState(null);
  const [lessons, setLessons] = useState([]);
  const [error, setError] = useState("");
  const [tab, setTab] = useState("overview");
  const [insightsView, setInsightsView] = useState(false);

  const loadWeddings = useCallback(async (pick) => {
    const ws = await get("/weddings");
    setWeddings(ws);
    setSelected((cur) => pick ?? cur ?? ws[0]?.id ?? null);
  }, []);

  const load = useCallback(async () => {
    if (!selected) return;
    const w = `/weddings/${selected}`;
    const [ws, conflicts, bookings, facts, changes, drafts, reminders, budget] = await Promise.all([
      get("/weddings"),
      get(`${w}/conflicts?top=3`),
      get(`${w}/bookings?status=pending`),
      get(`${w}/facts`),
      get(`${w}/changes`),
      get(`${w}/drafts?status=pending`),
      get(`${w}/reminders`),
      get(`${w}/budget`),
    ]);
    setWeddings(ws);
    setData({ conflicts, bookings, facts, changes, drafts, reminders, budget });
    get("/budget/insights").then(setInsights).catch(() => {});
    get("/lessons").then(setLessons).catch(() => {}); // Hindsight recall: don't hold up the page
  }, [selected]);

  useEffect(() => {
    loadWeddings().catch((e) => setError(e.message));
  }, [loadWeddings]);
  useEffect(() => {
    load().catch((e) => setError(e.message));
  }, [load]);

  // every planner action goes through here, then the page refetches
  async function act(path, body) {
    setError("");
    try {
      await post(path, body);
    } catch (e) {
      setError(e.message);
    }
    await load().catch((e) => setError(e.message));
  }

  const wedding = weddings.find((w) => w.id === selected);
  const pick = (w) => {
    setSelected(w.id);
    setInsightsView(false);
    setTab(w.status === "intake" ? "reality" : "overview");
  };
  const TABS = [["overview", "Overview"], ["budget", "Budget"], ["reality", "Reality check"], ["memory", "Memory"]];

  return (
    <div className="layout">
      <aside>
        <h2>Weddings</h2>
        <ul>
          {weddings.map((w) => (
            <li key={w.id}>
              <button className={w.id === selected && !insightsView ? "active" : ""} onClick={() => pick(w)}>
                {w.name}
                <small>{w.date}{w.status !== "active" && ` · ${w.status}`}</small>
              </button>
            </li>
          ))}
        </ul>
        <button className={`secondary nav ${insightsView ? "active" : ""}`} onClick={() => setInsightsView(true)}>
          Insights: price book
        </button>
        <CreateWedding onCreated={(id) => loadWeddings(id)} />
      </aside>
      <main>
        {insightsView && (
          <div className="grid">
            <PriceBook />
            <BudgetInsights data={insights} />
          </div>
        )}
        {!insightsView && wedding && (
          <header>
            <h1>{wedding.name}</h1>
            <p>
              {[wedding.date, wedding.venue, `${wedding.guest_count} guests (planned)`].filter(Boolean).join(" · ")} ·{" "}
              <a href={wedding.invite_link}>invite link</a>
            </p>
            <button onClick={() => act(`/weddings/${selected}/checks`)}>Re-run checks</button>
            {wedding.status === "completed" ? (
              <span className="tag">completed</span>
            ) : (
              <button
                className="secondary"
                onClick={async () => {
                  if (!window.confirm(`Wrap up ${wedding.name}? Anonymised lessons are saved, then this wedding's private memory is deleted for good.`)) return;
                  await act(`/weddings/${selected}/wrap-up`);
                  await loadWeddings(selected);
                }}
              >
                Wrap up wedding
              </button>
            )}
          </header>
        )}
        {error && <p className="err" role="alert">{error}</p>}
        {!insightsView && wedding && (
          <>
            <nav className="tabs" role="tablist">
              {TABS.map(([key, name]) => (
                <button key={key} role="tab" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => setTab(key)}>
                  {name}
                </button>
              ))}
            </nav>
            <div className="grid">
              {tab === "overview" && (
                <>
                  <Priorities items={data.conflicts} act={act} />
                  <PendingBookings items={data.bookings} act={act} />
                  <Drafts items={data.drafts} act={act} weddingId={selected} />
                  <Reminders items={data.reminders} act={act} weddingId={selected} />
                  <ChangeLog items={data.changes} />
                  <VendorNote act={act} weddingId={selected} />
                </>
              )}
              {tab === "budget" && <BudgetCard b={data.budget} act={act} weddingId={selected} />}
              {tab === "reality" && <RealityCheck weddingId={selected} />}
              {tab === "memory" && (
                <>
                  <Knowledge items={data.facts} />
                  <Lessons items={lessons} />
                </>
              )}
            </div>
          </>
        )}
      </main>
    </div>
  );
}
