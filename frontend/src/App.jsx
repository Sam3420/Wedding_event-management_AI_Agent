import { useCallback, useEffect, useState } from "react";
import { get, post } from "./api.js";
import { BudgetCard, BudgetInsights } from "./budget.jsx";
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

  return (
    <div className="layout">
      <aside>
        <h2>Weddings</h2>
        <ul>
          {weddings.map((w) => (
            <li key={w.id}>
              <button className={w.id === selected ? "active" : ""} onClick={() => setSelected(w.id)}>
                {w.name}
                <small>{w.date}</small>
              </button>
            </li>
          ))}
        </ul>
        <CreateWedding onCreated={(id) => loadWeddings(id)} />
      </aside>
      <main>
        {wedding && (
          <header>
            <h1>{wedding.name}</h1>
            <p>
              {wedding.date} · {wedding.venue} · {wedding.guest_count} guests (planned) ·{" "}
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
        <div className="grid">
          <BudgetCard b={data.budget} act={act} weddingId={selected} />
          <Priorities items={data.conflicts} act={act} />
          <PendingBookings items={data.bookings} act={act} />
          <Drafts items={data.drafts} act={act} weddingId={selected} />
          <Reminders items={data.reminders} act={act} weddingId={selected} />
          <ChangeLog items={data.changes} />
          <Knowledge items={data.facts} />
          <VendorNote act={act} weddingId={selected} />
          <Lessons items={lessons} />
          <BudgetInsights data={insights} />
        </div>
      </main>
    </div>
  );
}
