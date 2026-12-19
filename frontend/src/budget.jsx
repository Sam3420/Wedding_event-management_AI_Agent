import { useState } from "react";
import { Amount, Chip, Icon, Status, day, inr } from "./ui.jsx";

export { inr };
const label = (c) => c.replace("_", " & ").replace(/^./, (x) => x.toUpperCase());

function Tile({ name, children, note }) {
  return (
    <div className="tile">
      <span className="label">{name}</span>
      <strong className="tile-value">{children}</strong>
      {note && <span className="label">{note}</span>}
    </div>
  );
}

function Proposal({ p, act }) {
  if (p.status !== "pending") {
    return <p className="muted">Last proposal {p.status} ({inr(p.saving)} of cuts).</p>;
  }
  return (
    <div className="callout">
      <div className="row-wrap">
        <span className="pill">Proposal</span>
        <Chip title="Protected categories come from what the family said, recalled from memory">based on remembered priorities</Chip>
        {p.needs_ok_from.map((n) => (
          <Status key={n.name} kind="risk">Needs OK from {n.name}</Status>
        ))}
      </div>
      <p className="explanation">{p.explanation}</p>
      {p.options.length > 0 && (
        <ul className="rows">
          {p.options.map((o) => (
            <li key={o.id}>
              <span>{o.description} <span className="muted">· {label(o.category)}</span></span>
              <span className="num">{inr(o.saving)}</span>
            </li>
          ))}
        </ul>
      )}
      <div className="actions">
        <button onClick={() => act(`/budget/proposals/${p.id}/approve`)}>Approve</button>
        <button className="secondary" onClick={() => act(`/budget/proposals/${p.id}/reject`)}>Reject</button>
      </div>
    </div>
  );
}

export function BudgetCard({ b, act, weddingId }) {
  const [target, setTarget] = useState("");
  if (!b || !b.total_budget) {
    return (
      <section className="panel">
        <h2>Budget</h2>
        <p className="empty">No budget set for this wedding. Add one when you create the wedding.</p>
      </section>
    );
  }
  const pending = b.proposal?.status === "pending" && b.proposal.kind === "guest_change";
  const head = pending ? b.projected_headroom : b.headroom;
  return (
    <section className="panel wide budget">
      <div className="panel-head">
        <h2>Budget</h2>
        <Status kind={head < 0 ? "over" : "under"}>{head < 0 ? "Over budget" : "Within budget"}</Status>
      </div>
      <div className="hero">
        <span className="label">{pending ? `Headroom after ${b.proposal.new_count} guests` : "Headroom"}</span>
        <Amount value={head} className={`hero-num ${head < 0 ? "is-over" : "is-under"}`} />
        <span className="label">{head < 0 ? `Over by ${inr(-head)}` : `${inr(head)} left to spend`}</span>
      </div>
      <div className="tiles">
        <Tile name="Budget"><Amount value={b.total_budget} /></Tile>
        <Tile name="Committed"><Amount value={b.committed} /></Tile>
        <Tile name="Add-ons" note={`${b.addon_share_pct}% of committed`}><Amount value={b.addons_total} /></Tile>
      </div>

      {b.requests.map((r, i) => (
        <div key={i} className="callout">
          <p><strong>Request from {r.who}:</strong> {r.value} guests. Not confirmed, so the guest count is unchanged.</p>
          <Chip>{r.who}, {day(r.date)}</Chip>
        </div>
      ))}

      {b.proposal && <Proposal p={b.proposal} act={act} />}

      <div className="two-col">
        <div>
          <h3>Remembered priorities</h3>
          <ul className="rows">
            {b.priorities.map((p) => (
              <li key={p.category}>
                <span>
                  {p.priority === "non_negotiable" && <span className="lock" role="img" aria-label="protected"><Icon name="lock" size={14} /></span>}
                  <strong>{label(p.category)}</strong>{" "}
                  <span className="muted">{p.priority === "non_negotiable" ? "protected" : "flexible"}</span>
                </span>
                <Chip>{p.who}, {day(p.date)}</Chip>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h3>Add-ons since the original plan</h3>
          <ul className="rows">
            {b.addons.map((a) => (
              <li key={a.id}>
                <span>
                  {a.description}
                  <div><Chip>{a.requested_by_name ?? "family"}, {day(a.requested_on)}</Chip></div>
                </span>
                <span className="num">{inr(a.amount)}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>

      <form
        className="inline-form"
        onSubmit={(e) => {
          e.preventDefault();
          act(`/weddings/${weddingId}/budget/savings`, { target: Number(target) }).then(() => setTarget(""));
        }}
      >
        <label>
          Where can we save? (₹)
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
      <h2>Where past weddings ran over</h2>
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
            <span className="num">{r.avg_overrun_pct > 0 ? "+" : ""}{r.avg_overrun_pct}%</span>
          </li>
        ))}
      </ul>
      <h3>Lessons</h3>
      <p className="muted">
        {data.lessons_from === "hindsight"
          ? "Recalled from the planner-lessons memory (planner only, never shown to families)."
          : "Computed from past weddings (memory is unavailable)."}
      </p>
      <ul className="rows">
        {data.lessons.map((l, i) => <li key={i}><span>{l}</span></li>)}
      </ul>
    </section>
  );
}
