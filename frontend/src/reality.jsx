import { useEffect, useRef, useState } from "react";
import { get, post } from "./api.js";
import { Amount, Chip, Icon, Skeleton, Status, celebrate, day, inr, monthYear, useStaggerIn } from "./ui.jsx";

const ACTIONS = ["keep", "swap", "drop"];
const TAG = { must: "Must-have", want: "Want", nice: "Nice-to-have" };

function Lock() {
  return <span className="lock" role="img" aria-label="locked"><Icon name="lock" size={14} /></span>;
}

// Budget, wishlist (with its range) and the fitted plan on one scale.
export function GapBar({ c }) {
  const max = Math.max(c.high, c.budget, c.plan?.total_with_reserve ?? 0);
  const pct = (n) => `${(n / max) * 100}%`;
  const over = c.gap > 0;
  const fits = c.plan?.fits;
  return (
    <div className="gapbar" role="img"
         aria-label={`Budget ${inr(c.budget)}, wishlist ${inr(c.expected)}, plan ${c.plan ? inr(c.plan.total_with_reserve) : "none"}`}>
      <div className="gap-row">
        <span className="label">Budget</span>
        <div className="bar-track">
          <span className="bar neutral" style={{ width: pct(c.target) }} title={`Spendable ${inr(c.target)}`} />
          <span className="bar reserve" style={{ width: pct(c.reserve) }} title={`${c.reserve_pct}% reserve ${inr(c.reserve)}`} />
        </div>
        <span className="num">{inr(c.budget)}</span>
      </div>
      <div className="gap-row">
        <span className="label">Full wishlist</span>
        <div className="bar-track">
          <span className={`bar ${over ? "over" : "under"}`} style={{ width: pct(c.expected) }} title={`Expected ${inr(c.expected)}`} />
          <span className="whisker" style={{ left: pct(c.low), width: `calc(${pct(c.high)} - ${pct(c.low)})` }}
                title={`Range ${inr(c.low)} – ${inr(c.high)}`} />
        </div>
        <span className="num">{inr(c.expected)}</span>
      </div>
      {c.plan && (
        <div className="gap-row">
          <span className="label">Plan + reserve</span>
          <div className="bar-track">
            <span className={`bar ${fits ? "under" : "over"}`} style={{ width: pct(c.plan.total_with_reserve) }}
                  title={`Plan ${inr(c.plan.total)} + reserve ${inr(c.reserve)}`} />
          </div>
          <span className="num">{inr(c.plan.total_with_reserve)}</span>
        </div>
      )}
      <p className="legend">
        <span><i className="key neutral" /> spendable</span>
        <span><i className="key reserve" /> {c.reserve_pct}% reserve</span>
        <span><i className="key whisker-key" /> realistic range</span>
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
        <tr><th>Wish</th><th className="right">Realistic cost</th><th>In the plan</th><th>Planner choice</th></tr>
      </thead>
      <tbody>
        {lines.map((l) => {
          const locked = l.tag === "must";
          return (
            <tr key={l.id} className={locked ? "locked" : ""}>
              <td data-label="Wish">
                <span className="wish-name">{locked && <Lock />}{l.wish}</span>
                <span className={`tag ${l.tag}`}>{TAG[l.tag]}</span>
              </td>
              <td data-label="Realistic cost" className="right">
                {l.needs_quote ? (
                  <Status kind="risk">Needs a quote</Status>
                ) : (
                  <>
                    <span className="num">{inr(l.expected)}</span>
                    <div className="label">{inr(l.low)} – {inr(l.high)} · based on {l.seen_times} weddings</div>
                  </>
                )}
              </td>
              <td data-label="In the plan">
                {l.change?.to_name ? <>→ {l.change.to_name}</> : l.plan === "dropped" ? <span className="muted">Dropped</span> : l.plan === "needs_quote" ? "—" : <span className="muted">Kept</span>}
              </td>
              <td data-label="Planner choice">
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
  const ref = useRef(null);
  useStaggerIn(ref, plan ? plan.changes.map((c) => c.item_id + c.action).join() : "none");
  if (!plan) {
    return <Status kind="over">No mix of swaps and drops closes the gap. Raise the budget or ask the couple to drop more.</Status>;
  }
  if (!plan.changes.length) return <p className="empty">No changes needed: the wishlist fits.</p>;
  return (
    <ul className="changes" ref={ref}>
      {plan.changes.map((ch) => (
        <li key={ch.item_id} className="stagger">
          <div className="change-main">
            <span>
              <strong>{ch.wish}</strong> <span className="arrow">→</span>{" "}
              {ch.action === "drop" ? <span className="muted">Drop</span> : ch.to_name}
            </span>
            <span className="num saving">−{inr(ch.saving)}</span>
          </div>
          {ch.evidence && (
            <div className="evidence">
              <Chip title="From the planner's past weddings (planner-lessons memory)">
                {ch.seen_month ? `seen at a ${monthYear(ch.seen_month)} wedding` : "from past weddings"}
              </Chip>
              <span>{ch.evidence}</span>
            </div>
          )}
          {ch.add_back && <div className="label">Want it back? {ch.add_back.name} is {inr(ch.add_back.cost)}.</div>}
        </li>
      ))}
      <li className="total">
        <span>Total saving</span>
        <span className="num">−<Amount value={plan.saving} /></span>
      </li>
    </ul>
  );
}

function ClientMessagePreview({ draft, onSend, sent, busy }) {
  const [text, setText] = useState(draft);
  const button = useRef(null);
  useEffect(() => setText(draft), [draft]);
  useEffect(() => {
    if (sent) celebrate(button.current); // after the re-render, so the petals leave the button where it now is
  }, [sent]);
  return (
    <div className="message">
      <textarea rows={7} value={text} onChange={(e) => setText(e.target.value)} aria-label="Message to the client" />
      <div className="actions">
        <button ref={button} disabled={busy || !text.trim()} onClick={() => onSend(text)}>Approve &amp; send</button>
        {sent && <Status kind="under">Sent to the couple on Telegram</Status>}
        <span className="label">Nothing reaches the couple until you approve.</span>
      </div>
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
    <form className="stack-form" onSubmit={submit}>
      <label>
        Wishlist or one wish
        <textarea rows={2} required value={text} onChange={(e) => setText(e.target.value)}
                  placeholder="Paste the couple's mood board, or one wish such as Guest transfers" />
      </label>
      <div className="actions">
        <label className="inline">
          Tag
          <select value={tag} onChange={(e) => setTag(e.target.value)}>
            <option value="">Full message: let the agent read the tags</option>
            <option value="must">One wish: must-have</option>
            <option value="want">One wish: want</option>
            <option value="nice">One wish: nice-to-have</option>
          </select>
        </label>
        <button disabled={busy}>{busy ? "Matching to the price book…" : "Add"}</button>
      </div>
      {error && <p className="err" role="alert">{error}</p>}
    </form>
  );
}

export function RealityCheck({ weddingId, inviteLink }) {
  const [c, setC] = useState(null);
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [copied, setCopied] = useState(false);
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
    setC(null);
    setSent(false);
    run(get(path));
  }, [path]);

  const empty = c && !c.lines.length;
  const over = c && c.gap > 0;
  return (
    <section className="panel wide reality">
      <div className="panel-head">
        <h2>Wishlist reality check</h2>
        {c && !empty && (
          <Status kind={over ? "over" : "under"} big>
            {over ? <>Wishlist over by {inr(c.gap)}</> : "Wishlist fits the budget"}
          </Status>
        )}
      </div>
      {error && <p className="err" role="alert">{error}</p>}
      {!c && !error && <Skeleton lines={5} />}
      {empty && (
        <div className="empty-state">
          <Icon name="flower" size={28} />
          <p><strong>No wishlist yet.</strong> Share the invite link with the couple: when they send their mood board on Telegram, the agent prices it here.</p>
          {inviteLink && (
            <button className="secondary" onClick={() => navigator.clipboard?.writeText(inviteLink).then(() => setCopied(true))}>
              {copied ? "Copied" : "Copy invite link"}
            </button>
          )}
        </div>
      )}
      {c && !empty && (
        <>
          <div className="tiles">
            <div className="tile">
              <span className="label">Spendable budget</span>
              <strong className="tile-value"><Amount value={c.target} /></strong>
              <span className="label">{inr(c.budget)} minus {c.reserve_pct}% reserve</span>
            </div>
            <div className="tile">
              <span className="label">Wishlist, realistic</span>
              <strong className={`tile-value ${over ? "is-over" : ""}`}><Amount value={c.expected} /></strong>
              <span className="label">{inr(c.low)} – {inr(c.high)}</span>
            </div>
            <div className="tile">
              <span className="label">Proposed plan</span>
              <strong className={`tile-value ${c.plan?.fits ? "is-under" : "is-over"}`}>
                {c.plan ? <Amount value={c.plan.total_with_reserve} /> : "—"}
              </strong>
              <span className="label">{c.plan?.fits ? "fits, including the reserve" : "does not fit yet"}</span>
            </div>
          </div>
          <GapBar c={c} />
          <p className="label">
            Priced from what things actually cost at past weddings, not vendor quotes: quotes ran {c.quote_gap_pct}% below the final bills.
          </p>

          {c.summary && (
            <div className="callout agent">
              <Chip title="Written by the agent from the numbers above; every amount is checked">agent summary</Chip>
              <p>{c.summary}</p>
            </div>
          )}

          {c.protected.length > 0 && (
            <>
              <h3>Protected: the agent won't touch these</h3>
              <ul className="protected">
                {c.protected.map((p) => (
                  <li key={p.wish}><Lock /> <span className="cap">{p.wish}</span> <Chip>{p.who}, {day(p.date)}</Chip></li>
                ))}
              </ul>
            </>
          )}

          <h3>Proposed changes</h3>
          <div className={busy ? "dim" : ""} aria-busy={busy}><ChangeList plan={c.plan} /></div>

          <h3>Every wish</h3>
          <WishTable lines={c.lines} busy={busy}
                     onAdjust={(item_id, action) => run(post(`${path}/adjust`, { item_id, action }))} />

          {c.plan && (
            <>
              <h3>Message to the couple</h3>
              <ClientMessagePreview
                draft={c.client_draft}
                sent={sent}
                busy={busy}
                onSend={async (client_message) => {
                  setSent(false);
                  // approve returns the bare numbers; refetch to keep the agent's texts
                  setSent(await run(post(`${path}/approve`, { approved_by: "planner", client_message }).then(() => get(path))));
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

// Insights: what each item actually cost; fixed and per-guest items on separate scales.
function RangeBars({ items, unitNote }) {
  const max = Math.max(...items.map((i) => i.high));
  const pct = (n) => `${(n / max) * 100}%`;
  return (
    <ul className="bars ranges">
      {items.map((i) => (
        <li key={i.id} title={`${i.name}: ${inr(i.low)} – ${inr(i.high)}, median ${inr(i.median)} from ${i.seen_times} weddings`}>
          <span className="bar-name">{i.name}</span>
          <div className="bar-track">
            <span className="range" style={{ left: pct(i.low), width: `max(4px, calc(${pct(i.high)} - ${pct(i.low)}))` }} />
            <span className="median" style={{ left: pct(i.median) }} />
          </div>
          <span className="num">{inr(i.median)}{unitNote}</span>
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
  if (!pb) return <section className="panel wide"><Skeleton lines={6} /></section>;
  const fixed = pb.items.filter((i) => i.unit === "fixed");
  const perGuest = pb.items.filter((i) => i.unit === "per_guest");
  return (
    <section className="panel wide">
      <div className="panel-head">
        <h2>Price book: what things actually cost</h2>
        <Status kind="risk">Quotes ran {pb.quote_gap_pct}% below final bills</Status>
      </div>
      <p className="muted">
        {pb.items.length} items from past weddings. The bar runs from the lowest to the highest final bill; the tick is the median.
        Every wedding you wrap up adds its bills here, so the estimates sharpen over time.
      </p>
      <div className="two-col">
        <div>
          <h3>Per wedding</h3>
          <RangeBars items={fixed} unitNote="" />
        </div>
        <div>
          <h3>Per guest</h3>
          <RangeBars items={perGuest} unitNote="/guest" />
          <h3>Swaps that worked</h3>
          <ul className="rows">
            {pb.lessons.map((l) => (
              <li key={l.from}>
                <span>
                  <strong>{l.from}</strong> <span className="arrow">→</span> {l.to}
                  <div className="muted">{l.evidence}</div>
                </span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}
