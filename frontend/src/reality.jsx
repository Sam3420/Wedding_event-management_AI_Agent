import { useEffect, useState } from "react";
import { get, post } from "./api.js";
import { inr } from "./budget.jsx";

const lakh = (n) => "₹" + (n / 100000).toFixed(1) + "L";
const ACTIONS = ["keep", "swap", "drop"];
const TAG = { must: "must-have", want: "want", nice: "nice-to-have" };

// Budget, wishlist (with its range) and the fitted plan on one scale.
export function GapBar({ c }) {
  const max = Math.max(c.high, c.budget, c.plan?.total_with_reserve ?? 0);
  const pct = (n) => `${(n / max) * 100}%`;
  const over = c.gap > 0;
  const fits = c.plan?.fits;
  return (
    <div className="gapbar" role="img" aria-label={`Budget ${inr(c.budget)}, wishlist ${inr(c.expected)}, plan ${c.plan ? inr(c.plan.total_with_reserve) : "none"}`}>
      <div className="gap-row">
        <span>Budget</span>
        <div className="bar-track">
          <span className="bar neutral" style={{ width: pct(c.target) }} title={`Spendable ${inr(c.target)}`} />
          <span className="bar reserve" style={{ width: pct(c.reserve) }} title={`${c.reserve_pct}% reserve ${inr(c.reserve)}`} />
        </div>
        <span className="bar-value">{lakh(c.budget)}</span>
      </div>
      <div className="gap-row">
        <span>Full wishlist</span>
        <div className="bar-track">
          <span className={`bar ${over ? "over" : "under"}`} style={{ width: pct(c.expected) }} title={`Expected ${inr(c.expected)}`} />
          <span className="whisker" style={{ left: pct(c.low), width: `calc(${pct(c.high)} - ${pct(c.low)})` }}
                title={`Range ${inr(c.low)} – ${inr(c.high)}`} />
        </div>
        <span className="bar-value">{lakh(c.expected)}</span>
      </div>
      {c.plan && (
        <div className="gap-row">
          <span>Plan + reserve</span>
          <div className="bar-track">
            <span className={`bar ${fits ? "under" : "over"}`} style={{ width: pct(c.plan.total_with_reserve) }}
                  title={`Plan ${inr(c.plan.total)} + reserve ${inr(c.reserve)}`} />
          </div>
          <span className="bar-value">{lakh(c.plan.total_with_reserve)}</span>
        </div>
      )}
      <p className={over ? "bad" : "good"}>
        {over ? `✕ Over the spendable budget by ${inr(c.gap)}` : "✓ The full wishlist fits"}
        {" · "}range {inr(c.low)} – {inr(c.high)}
        {c.plan && (fits ? ` · ✓ plan fits at ${inr(c.plan.total_with_reserve)} with reserve` : " · ✕ no plan closes the gap")}
      </p>
    </div>
  );
}

function current(line) {
  if (line.override) return line.override;
  return { swapped: "swap", dropped: "drop" }[line.plan] ?? "keep";
}

export function WishTable({ lines, onAdjust, busy }) {
  return (
    <table className="wishes">
      <thead>
        <tr><th>Wish</th><th>Realistic cost</th><th>Plan</th><th>Planner choice</th></tr>
      </thead>
      <tbody>
        {lines.map((l) => {
          const locked = l.tag === "must";
          return (
            <tr key={l.id} className={locked ? "locked" : ""}>
              <td>
                {l.wish}{" "}
                <span className={`tag ${l.tag}`}>{locked ? "🔒 " : ""}{TAG[l.tag]}</span>
              </td>
              <td>
                {l.needs_quote ? (
                  <span className="tag warn">needs a quote</span>
                ) : (
                  <>
                    {inr(l.expected)}
                    <div className="muted">{inr(l.low)} – {inr(l.high)}, based on {l.seen_times} weddings</div>
                  </>
                )}
              </td>
              <td>{l.change?.to_name ? `→ ${l.change.to_name}` : l.plan}</td>
              <td>
                {!l.needs_quote && (
                  <div className="seg" role="group" aria-label={`Choice for ${l.wish}`}>
                    {ACTIONS.map((a) => (
                      <button
                        key={a}
                        className={current(l) === a ? "on" : ""}
                        aria-pressed={current(l) === a}
                        disabled={busy || locked || (a !== "keep" && !l.can.includes(a))}
                        title={locked ? "Must-have: the client asked for this" : a === "drop" && l.tag === "want" ? "Wants can only be swapped" : ""}
                        onClick={() => onAdjust(l.item_id, a)}
                      >
                        {a[0].toUpperCase() + a.slice(1)}
                      </button>
                    ))}
                  </div>
                )}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

export function ChangeList({ plan }) {
  if (!plan) return <p className="bad">✕ No combination of swaps and drops closes the gap. Raise the budget or ask the client to drop more.</p>;
  if (!plan.changes.length) return <p className="muted">No changes needed.</p>;
  return (
    <ul className="list">
      {plan.changes.map((ch) => (
        <li key={ch.item_id}>
          <strong>{ch.wish}</strong> → {ch.action === "drop" ? "drop" : ch.to_name} · saves <strong>{inr(ch.saving)}</strong>
          {ch.add_back && <span className="muted"> ({ch.add_back.name} is {inr(ch.add_back.cost)} if they want it back)</span>}
          {ch.evidence && <p className="lesson-warning"><span className="tag memory">from past weddings</span> {ch.evidence}</p>}
        </li>
      ))}
      <li>Total saving <strong>{inr(plan.saving)}</strong> · plan {inr(plan.total)}</li>
    </ul>
  );
}

function ClientMessagePreview({ draft, onSend, sent }) {
  const [text, setText] = useState(draft);
  useEffect(() => setText(draft), [draft]);
  return (
    <div>
      <textarea rows={7} value={text} onChange={(e) => setText(e.target.value)} aria-label="Message to the client" />
      <button disabled={!text.trim()} onClick={() => onSend(text)}>Approve &amp; send</button>
      {sent && <span className="ok"> Sent to the client on Telegram.</span>}
    </div>
  );
}

function WishlistForm({ weddingId, onAdded }) {
  const [text, setText] = useState("");
  const [tag, setTag] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await post(`/weddings/${weddingId}/wishlist`, { text, tag: tag || null });
      setText("");
      onAdded();
    } catch (err) {
      setError(err.message);
    }
    setBusy(false);
  }
  return (
    <form className="inline" onSubmit={submit}>
      <textarea rows={2} required value={text} onChange={(e) => setText(e.target.value)}
                placeholder="Paste the client's wishlist, or one wish (e.g. Guest transfers)" aria-label="Wishlist" />
      <label>
        One wish, tagged{" "}
        <select value={tag} onChange={(e) => setTag(e.target.value)}>
          <option value="">no: parse a full message</option>
          <option value="must">must-have</option>
          <option value="want">want</option>
          <option value="nice">nice-to-have</option>
        </select>
      </label>{" "}
      <button disabled={busy}>{busy ? "Matching…" : "Add"}</button>
      {error && <p className="err" role="alert">{error}</p>}
    </form>
  );
}

export function RealityCheck({ weddingId }) {
  const [c, setC] = useState(null);
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");
  const path = `/weddings/${weddingId}/reality-check`;

  async function run(p) {
    setBusy(true);
    setError("");
    try {
      setC(await p);
      return true;
    } catch (e) {
      setError(e.message);
      return false;
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    setSent(false);
    run(get(path));
  }, [path]);

  const empty = c && !c.lines.length;
  return (
    <section className="panel wide">
      <h2>Wishlist reality check</h2>
      {error && <p className="err" role="alert">{error}</p>}
      {!c && !error && <p className="muted">Pricing the wishlist…</p>}
      {empty && <p className="muted">No wishlist yet. The client can send their mood board on Telegram, or add it below.</p>}
      {c && !empty && (
        <>
          <div className="stats">
            <div className="stat"><span className="muted">Budget</span><strong>{inr(c.budget)}</strong></div>
            <div className="stat"><span className="muted">{c.reserve_pct}% reserve</span><strong>{inr(c.reserve)}</strong></div>
            <div className="stat"><span className="muted">Spendable</span><strong>{inr(c.target)}</strong></div>
            <div className="stat"><span className="muted">Wishlist</span><strong className={c.gap > 0 ? "bad" : ""}>{inr(c.expected)}</strong></div>
            <div className="stat"><span className="muted">Gap</span><strong className={c.gap > 0 ? "bad" : ""}>{inr(Math.max(c.gap, 0))}</strong></div>
          </div>
          <GapBar c={c} />
          <p className="muted">
            Priced from what things actually cost at past weddings, not vendor quotes (quotes ran {c.quote_gap_pct}% below final bills).
          </p>
          {c.summary && <p className="explanation"><span className="tag memory">agent</span> {c.summary}</p>}
          {c.protected.length > 0 && (
            <p className="muted">
              Protected:{" "}
              {c.protected.filter((p) => p.tag === "must").map((p) => `${p.wish} (${p.who}, ${p.date})`).join("; ")}
            </p>
          )}
          <h3>Proposed changes</h3>
          <ChangeList plan={c.plan} />
          <h3>Every wish</h3>
          <WishTable lines={c.lines} busy={busy}
                     onAdjust={(item_id, action) => run(post(`${path}/adjust`, { item_id, action }))} />
          {c.plan && (
            <>
              <h3>Message to the client</h3>
              <ClientMessagePreview
                draft={c.client_draft}
                sent={sent}
                onSend={async (client_message) => {
                  // approve returns the bare numbers; refetch to keep the agent's texts
                  const ok = await run(post(`${path}/approve`, { approved_by: "planner", client_message }).then(() => get(path)));
                  setSent(ok);
                }}
              />
            </>
          )}
        </>
      )}
      <h3>Add to the wishlist</h3>
      <WishlistForm weddingId={weddingId} onAdded={() => run(get(path))} />
    </section>
  );
}

// Insights: what each item actually cost, fixed and per-guest items on separate scales.
function RangeBars({ items, unitNote }) {
  const max = Math.max(...items.map((i) => i.high));
  const pct = (n) => `${(n / max) * 100}%`;
  return (
    <ul className="bars ranges">
      {items.map((i) => (
        <li key={i.id} title={`${i.name}: ${inr(i.low)} – ${inr(i.high)}, median ${inr(i.median)} from ${i.seen_times} weddings`}>
          <span>{i.name}</span>
          <div className="bar-track">
            <span className="range" style={{ left: pct(i.low), width: `max(3px, calc(${pct(i.high)} - ${pct(i.low)}))` }} />
            <span className="median" style={{ left: pct(i.median) }} />
          </div>
          <span className="bar-value">{inr(i.median)}{unitNote}</span>
        </li>
      ))}
    </ul>
  );
}

export function PriceBook() {
  const [pb, setPb] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    get("/price-book").then(setPb).catch((e) => setError(e.message));
  }, []);
  if (error) return <p className="err" role="alert">{error}</p>;
  if (!pb) return null;
  const fixed = pb.items.filter((i) => i.unit === "fixed");
  const perGuest = pb.items.filter((i) => i.unit === "per_guest");
  return (
    <section className="panel wide">
      <h2>Price book: what things actually cost</h2>
      <p className="muted">
        {pb.items.length} items from past weddings. Bar = lowest to highest final bill, tick = median. Vendor quotes ran{" "}
        <strong>{pb.quote_gap_pct}%</strong> below the final bills. Every wrapped-up wedding adds its bills here.
      </p>
      <h3>Per wedding</h3>
      <RangeBars items={fixed} unitNote="" />
      <h3>Per guest</h3>
      <RangeBars items={perGuest} unitNote="/guest" />
      <h3>Swaps that worked</h3>
      <ul className="list">
        {pb.lessons.map((l) => (
          <li key={l.from}><strong>{l.from} → {l.to}</strong><div className="muted">{l.evidence}</div></li>
        ))}
      </ul>
    </section>
  );
}
