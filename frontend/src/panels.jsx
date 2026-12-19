import { useState } from "react";
import { Chip } from "./ui.jsx";

const when = (ts) => (ts ? new Date(ts).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "");

function Panel({ title, empty, items, children }) {
  return (
    <section className="panel">
      <h2>{title}</h2>
      {items.length ? children : <p className="empty">{empty}</p>}
    </section>
  );
}

function ConflictCard({ c, rank, act }) {
  const [choice, setChoice] = useState(0);
  return (
    <li className="card">
      <div className="card-head">
        <span className="rank">{rank}</span>
        <span className="pill">{c.type.replaceAll("_", " ")}</span>
        {c.origin === "memory" && <Chip title="Found by comparing a message with what the agent remembers">found from memory</Chip>}
        <span className="label push">priority {c.score}</span>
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
      <div className="actions">
        <button onClick={() => act(`/conflicts/${c.id}/approve`, { option_idx: choice })}>Approve</button>
        <button className="secondary" onClick={() => act(`/conflicts/${c.id}/reject`)}>Reject</button>
      </div>
    </li>
  );
}

export function Priorities({ items, act }) {
  return (
    <Panel title="Top priorities" empty="Nothing needs you right now. Conflicts the agent finds will show up here, most urgent first." items={items}>
      <ol className="list">
        {items.map((c, i) => <ConflictCard key={c.id} c={c} rank={i + 1} act={act} />)}
      </ol>
    </Panel>
  );
}

export function PendingBookings({ items, act }) {
  return (
    <Panel title="Pending approvals" empty="No booking requests waiting. Families can book on Telegram, e.g. “Book Lotus Lawn on 14 Jan evening”." items={items}>
      <ul className="list">
        {items.map((b) => (
          <li key={b.id} className="card">
            <p>
              <strong>{b.resource}</strong> <span className="muted">{b.resource_type}</span>
              <br />
              {b.date} · {b.slot}{b.quantity ? ` · ${b.quantity}` : ""}
            </p>

            {b.lesson_warning && (
              <div className="callout">
                <Chip title="Recalled from the shared lessons of past weddings">lesson from a past wedding</Chip>
                <p className="explanation">{b.lesson_warning}</p>
              </div>
            )}

            <div className="actions">
              <button onClick={() => act(`/bookings/${b.id}/approve`)}>Approve</button>
              <button className="secondary" onClick={() => act(`/bookings/${b.id}/reject`)}>Reject</button>
            </div>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
export function ChangeLog({ items }) {
  return (
    <Panel title="Change log" empty="No changes yet. When a family updates something (“we're now 280 guests”), the old and new values land here." items={items}>
      <ul className="list">
        {items.map((c, i) => (
          <li key={i}>
            <strong>{c.entity} · {c.attribute}</strong>: <s>{c.old}</s> → {c.new}
            <div><Chip title={`Earlier value from ${c.old_source}`}>{c.source}, {when(c.changed_at)}</Chip></div>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

export function Knowledge({ items }) {
  return (
    <Panel title="What the agent knows" empty="Nothing remembered yet. Facts from chats and vendor messages appear here with their source." items={items}>
      <ul className="list">
        {items.map((f) => (
          <li key={f.id}>
            <strong>{f.entity} · {f.attribute}</strong>: {f.value}
            <div><Chip>{f.source}, {when(f.created_at)}</Chip></div>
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
        <span className="pill">{d.recipient_type}</span>
        <span className="muted">to {to} · {when(d.created_at)}</span>
      </div>
      {d.request && <p className="muted">Asked: {d.request}</p>}
      <label>
        Message
        <textarea rows={5} value={text} onChange={(e) => setText(e.target.value)} />
      </label>
      <div className="actions">
        <button onClick={() => act(`/drafts/${d.id}/approve`, { text })}>
          {d.recipient_type === "vendor" ? "Approve" : "Approve & send"}
        </button>
        <button className="secondary" onClick={() => act(`/drafts/${d.id}/reject`)}>Reject</button>
      </div>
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
        className="stack-form"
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
        <p className="empty">No drafts waiting. Ask the agent above, and approve before anything is sent.</p>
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
        className="stack-form"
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
        <p className="empty">No reminders yet.</p>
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
        className="stack-form"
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
        {items.map((l, i) => <li key={i}><Chip>past wedding</Chip> {l}</li>)}
      </ul>
    </Panel>
  );
}
