import { useState } from "react";

const when = (ts) => (ts ? new Date(ts).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "");

function Panel({ title, empty, items, children }) {
  return (
    <section className="panel">
      <h2>{title}</h2>
      {items.length ? children : <p className="muted">{empty}</p>}
    </section>
  );
}

function ConflictCard({ c, rank, act }) {
  const [choice, setChoice] = useState(0);
  return (
    <li className="card">
      <div className="card-head">
        <span className="rank">#{rank}</span>
        <span className="tag">{c.type.replace("_", " ")}</span>
        {c.origin === "memory" && <span className="tag memory" title="Found by comparing a message with what the agent remembers">found from memory</span>}
        <span className="muted">score {c.score}</span>
      </div>
      <p>{c.details}</p>
      <fieldset>
        <legend>Options</legend>
        {c.options.map((o, i) => (
          <label key={i}>
            <input type="radio" name={`c${c.id}`} checked={choice === i} onChange={() => setChoice(i)} />
            {o.label}
          </label>
        ))}
      </fieldset>
      <button onClick={() => act(`/conflicts/${c.id}/approve`, { option_idx: choice })}>Approve</button>
      <button className="secondary" onClick={() => act(`/conflicts/${c.id}/reject`)}>Reject</button>
    </li>
  );
}

export function Priorities({ items, act }) {
  return (
    <Panel title="Top priorities" empty="No open conflicts." items={items}>
      <ol className="list">
        {items.map((c, i) => <ConflictCard key={c.id} c={c} rank={i + 1} act={act} />)}
      </ol>
    </Panel>
  );
}

export function PendingBookings({ items, act }) {
  return (
    <Panel title="Pending approvals" empty="No pending booking requests." items={items}>
      <ul className="list">
        {items.map((b) => (
          <li key={b.id} className="card">
            <p>
              <strong>{b.resource}</strong> ({b.resource_type}) · {b.date} {b.slot}
              {b.quantity ? ` · ${b.quantity}` : ""}
            </p>

            {b.lesson_warning && (
              <p className="lesson-warning">
                <strong>Past planning lesson:</strong> {b.lesson_warning}
              </p>
            )}

            <button onClick={() => act(`/bookings/${b.id}/approve`)}>Approve</button>
            <button className="secondary" onClick={() => act(`/bookings/${b.id}/reject`)}>Reject</button>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
export function ChangeLog({ items }) {
  return (
    <Panel title="Change log" empty="No changes yet." items={items}>
      <ul className="list">
        {items.map((c, i) => (
          <li key={i}>
            <strong>{c.entity} · {c.attribute}</strong>: <s>{c.old}</s> → {c.new}
            <div className="muted">{c.source} · {when(c.changed_at)} (was: {c.old_source})</div>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

export function Knowledge({ items }) {
  return (
    <Panel title="What the agent knows" empty="No facts stored yet." items={items}>
      <ul className="list">
        {items.map((f) => (
          <li key={f.id}>
            <strong>{f.entity} · {f.attribute}</strong>: {f.value}
            <div className="muted">{f.source} · {when(f.created_at)}</div>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

function DraftCard({ d, act }) {
  const [text, setText] = useState(d.text);
  const to = d.recipient_type === "vendor" ? "vendor (you forward it)" : d.chat_id ? `customer ${d.chat_id}` : "all customers";
  return (
    <li className="card">
      <div className="card-head">
        <span className="tag">{d.recipient_type}</span>
        <span className="muted">to {to} · {when(d.created_at)}</span>
      </div>
      {d.request && <p className="muted">Asked: {d.request}</p>}
      <label>
        Message
        <textarea rows={5} value={text} onChange={(e) => setText(e.target.value)} />
      </label>
      <button onClick={() => act(`/drafts/${d.id}/approve`, { text })}>
        {d.recipient_type === "vendor" ? "Approve" : "Approve & send"}
      </button>
      <button className="secondary" onClick={() => act(`/drafts/${d.id}/reject`)}>Reject</button>
    </li>
  );
}

export function Drafts({ items, act, weddingId }) {
  const [request, setRequest] = useState("");
  const [recipient, setRecipient] = useState("customer");
  return (
    <section className="panel">
      <h2>Drafts awaiting approval</h2>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          act(`/weddings/${weddingId}/drafts`, { request, recipient_type: recipient }).then(() => setRequest(""));
        }}
      >
        <label>
          Ask the agent to draft
          <input value={request} onChange={(e) => setRequest(e.target.value)} placeholder="Remind the family about the sangeet timing" required />
        </label>
        <select value={recipient} onChange={(e) => setRecipient(e.target.value)} aria-label="Recipient">
          <option value="customer">customer</option>
          <option value="vendor">vendor</option>
        </select>
        <button type="submit">Draft</button>
      </form>
      {items.length ? (
        <ul className="list">{items.map((d) => <DraftCard key={d.id} d={d} act={act} />)}</ul>
      ) : (
        <p className="muted">No drafts waiting.</p>
      )}
    </section>
  );
}

const at = (ts) => new Date(ts).toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

export function Reminders({ items, act, weddingId }) {
  const [due, setDue] = useState("");
  const [text, setText] = useState("");
  const [audience, setAudience] = useState("customers");
  return (
    <section className="panel">
      <h2>Reminders</h2>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          // datetime-local is the planner's local time; send it with its offset
          act(`/weddings/${weddingId}/reminders`, { due_at: new Date(due).toISOString(), text, audience }).then(() => setText(""));
        }}
      >
        <label>
          When
          <input type="datetime-local" value={due} onChange={(e) => setDue(e.target.value)} required />
        </label>
        <label>
          Message
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Mehendi tomorrow at 4 pm" required />
        </label>
        <select value={audience} onChange={(e) => setAudience(e.target.value)} aria-label="Send to">
          <option value="customers">customers</option>
          <option value="planner">me (planner)</option>
        </select>
        <button type="submit">Add reminder</button>
      </form>
      {items.length ? (
        <ul className="list">
          {items.map((r) => (
            <li key={r.id}>
              <strong>{at(r.due_at)}</strong> · {r.text}
              <div className="muted">to {r.audience} · {r.sent ? "sent" : "scheduled"}</div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">No reminders.</p>
      )}
    </section>
  );
}

export function VendorNote({ act, weddingId }) {
  const [source, setSource] = useState("");
  const [text, setText] = useState("");
  return (
    <section className="panel">
      <h2>Log a vendor message</h2>
      <p className="muted">Paste an invoice or vendor message. The agent remembers it and checks it against every earlier promise.</p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          act(`/weddings/${weddingId}/notes`, { text, source }).then(() => setText(""));
        }}
      >
        <label>
          From
          <input value={source} onChange={(e) => setSource(e.target.value)} placeholder="Petal Studio invoice" required />
        </label>
        <label>
          Message
          <textarea rows={3} value={text} onChange={(e) => setText(e.target.value)} placeholder="Mandap flowers: white lilies, 40 bunches" required />
        </label>
        <button type="submit">Check against memory</button>
      </form>
    </section>
  );
}

export function Lessons({ items }) {
  return (
    <Panel title="Lessons from past weddings" empty="Nothing learned yet. Wrap up a wedding to turn its memory into lessons." items={items}>
      <p className="muted">Shared Hindsight memory, written by reflect when a wedding is wrapped up. Names of families are removed.</p>
      <ul className="list">
        {items.map((l, i) => <li key={i}>{l}</li>)}
      </ul>
    </Panel>
  );
}
