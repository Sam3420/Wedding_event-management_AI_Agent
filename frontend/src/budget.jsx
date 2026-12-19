import { useState } from "react";

// ₹4,86,000: Indian digit grouping; amounts are whole rupees computed by the API
export const inr = (n) => (n < 0 ? "-" : "") + "₹" + Math.abs(n).toLocaleString("en-IN");
const day = (iso) => (iso ? new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : "");
const label = (c) => c.replace("_", " & ").replace(/^./, (x) => x.toUpperCase());

function Stat({ name, value, bad }) {
  return (
    <div className="stat">
      <span className="muted">{name}</span>
      <strong className={bad ? "bad" : ""}>{value}</strong>
    </div>
  );
}

function Proposal({ p, act }) {
  if (p.status !== "pending") {
    return <p className="muted">Last proposal {p.status} ({inr(p.saving)} of cuts).</p>;
  }
  return (
    <div className="card proposal">
      <div className="card-head">
        <span className="tag">proposal</span>
        <span className="tag memory" title="Protected categories come from what the family said, recalled from memory">
          based on remembered priorities
        </span>
        {p.needs_ok_from.map((n) => (
          <span key={n.name} className="tag warn">needs OK from {n.name}</span>
        ))}
      </div>
      <p className="explanation">{p.explanation}</p>
      {p.options.length > 0 && (
        <ul className="cuts">
          {p.options.map((o) => (
            <li key={o.id}>
              {o.description} <span className="muted">({label(o.category)})</span> <strong>{inr(o.saving)}</strong>
            </li>
          ))}
        </ul>
      )}
      <button onClick={() => act(`/budget/proposals/${p.id}/approve`)}>Approve</button>
      <button className="secondary" onClick={() => act(`/budget/proposals/${p.id}/reject`)}>Reject</button>
    </div>
  );
}

export function BudgetCard({ b, act, weddingId }) {
  const [target, setTarget] = useState("");
  if (!b || !b.total_budget) {
    return (
      <section className="panel">
        <h2>Budget</h2>
        <p className="muted">No budget set for this wedding.</p>
      </section>
    );
  }
  const pending = b.proposal?.status === "pending" && b.proposal.kind === "guest_change";
  return (
    <section className="panel budget">
      <h2>Budget</h2>
      <div className="stats">
        <Stat name="Budget" value={inr(b.total_budget)} />
        <Stat name="Committed" value={inr(b.committed)} />
        <Stat name="Add-ons" value={`${inr(b.addons_total)} (${b.addon_share_pct}%)`} />
        <Stat name="Headroom" value={inr(b.headroom)} bad={b.headroom < 0} />
        {pending && (
          <Stat name={`After ${b.proposal.new_count} guests`} value={inr(b.projected_headroom)} bad={b.projected_headroom < 0} />
        )}
      </div>

      {b.requests.map((r, i) => (
        <p key={i} className="lesson-warning">
          <strong>Request from {r.who}:</strong> {r.value} guests ({day(r.date)}). Not confirmed, so the guest count is unchanged.
        </p>
      ))}

      {b.proposal && <Proposal p={b.proposal} act={act} />}

      <h3>Remembered priorities</h3>
      <ul className="list">
        {b.priorities.map((p) => (
          <li key={p.category}>
            <span className={`tag ${p.priority === "non_negotiable" ? "warn" : ""}`}>
              {p.priority === "non_negotiable" ? "protected" : "flexible"}
            </span>{" "}
            <strong>{label(p.category)}</strong> <span className="muted">· {p.who}, {day(p.date)}</span>
          </li>
        ))}
      </ul>

      <h3>Add-ons since the original plan</h3>
      <ul className="list">
        {b.addons.map((a) => (
          <li key={a.id}>
            {a.description} <strong>{inr(a.amount)}</strong>
            <div className="muted">
              {a.requested_by_name ?? "family"}, {day(a.requested_on)}{a.reason ? `: ${a.reason}` : ""}
            </div>
          </li>
        ))}
      </ul>

      <form
        className="inline"
        onSubmit={(e) => {
          e.preventDefault();
          act(`/weddings/${weddingId}/budget/savings`, { target: Number(target) }).then(() => setTarget(""));
        }}
      >
        <label>
          Where can we save? ₹
          <input type="number" min="1" value={target} onChange={(e) => setTarget(e.target.value)} placeholder="28000" required />
        </label>
        <button type="submit">Propose cuts</button>
      </form>
    </section>
  );
}

export function BudgetInsights({ data }) {
  if (!data?.categories?.length) return null;
  const rows = [...data.categories].sort((a, b) => b.avg_overrun_pct - a.avg_overrun_pct);
  const max = Math.max(...rows.map((r) => r.avg_overrun_pct), 1);
  return (
    <section className="panel">
      <h2>Budget insights</h2>
      <p className="muted">
        Average overrun per category across the last {data.weddings.length} weddings (actual vs planned).
      </p>
      <ul className="bars">
        {rows.map((r) => (
          <li key={r.category} title={`${label(r.category)}: planned ${inr(r.planned)}, actual ${inr(r.actual)}`}>
            <span className="bar-name">{label(r.category)}</span>
            <span className="bar-track">
              <span className="bar" style={{ width: `${(Math.max(r.avg_overrun_pct, 0) / max) * 100}%` }} />
            </span>
            <span className="bar-value">{r.avg_overrun_pct > 0 ? "+" : ""}{r.avg_overrun_pct}%</span>
          </li>
        ))}
      </ul>
      <h3>Lessons</h3>
      <p className="muted">
        {data.lessons_from === "hindsight"
          ? "Recalled from the planner-lessons memory bank (planner only, never shown to families)."
          : "Computed from the past-weddings table (Hindsight is unavailable)."}
      </p>
      <ul className="list">
        {data.lessons.map((l, i) => <li key={i}>{l}</li>)}
      </ul>
    </section>
  );
}
