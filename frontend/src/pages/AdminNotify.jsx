import { useEffect, useState } from "react";
import { CreditCard, Megaphone } from "lucide-react";
import { api, fmtDateTime } from "../api.js";

export default function NotifyTab({ plan }) {
  const [stats, setStats] = useState(null);
  const [f, setF] = useState({ title: "", body: "", audience: "all", bus_id: "" });
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState({ text: "", ok: true });
  const load = () => api("/admin/notifications").then(setStats).catch((e) => setMsg({ text: e.message, ok: false }));
  useEffect(() => { load(); }, []);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  const send = async (e) => {
    e.preventDefault(); setBusy("send"); setMsg({ text: "" });
    try {
      const r = await api("/admin/notifications", {
        method: "POST",
        body: { title: f.title, body: f.body, audience: f.audience, bus_id: f.audience === "bus" ? Number(f.bus_id) : null },
      });
      setMsg({ text: `Sent to ${r.sent} ${r.sent === 1 ? "person" : "people"}.`, ok: true });
      setF({ ...f, title: "", body: "" }); load();
    } catch (err) { setMsg({ text: err.message, ok: false }); } finally { setBusy(""); }
  };
  const remind = async () => {
    setBusy("remind"); setMsg({ text: "" });
    try { const r = await api("/admin/notifications/fee-reminder", { method: "POST" }); setMsg({ text: `Fee reminder sent to ${r.sent} students.`, ok: true }); load(); }
    catch (err) { setMsg({ text: err.message, ok: false }); } finally { setBusy(""); }
  };

  return (
    <div className="stack">
      <section className="card">
        <h2>Notifications</h2>
        {stats && (
          <div className="tiles">
            <div className="tile"><div className="tile-v">{stats.students}</div><div className="tile-l">registered students</div></div>
            <div className="tile"><div className="tile-v">{stats.push_subscribers}</div><div className="tile-l">with phone notifications on</div></div>
            <div className="tile"><div className="tile-v">{stats.unpaid_registered}</div><div className="tile-l">fee pending (registered)</div></div>
            <div className="tile"><div className="tile-v">{stats.arrival_alert_min} min</div><div className="tile-l">bus alert before arrival (automatic)</div></div>
          </div>
        )}
        <p className="small muted">
          Riders are alerted automatically when their bus is about {stats?.arrival_alert_min ?? 20} minutes from their stop, once per trip.
        </p>
      </section>

      <section className="card">
        <h3 className="row"><CreditCard size={18} /> Fee reminder</h3>
        <p className="small">
          Sends a reminder with the fee amount to the <strong>{stats?.unpaid_registered ?? "…"}</strong> registered students whose fee is pending.
          {stats?.unpaid_unregistered > 0 && <span className="muted"> ({stats.unpaid_unregistered} more haven't registered in the app yet, so they can't be reached here.)</span>}
        </p>
        <button className="btn primary" disabled={!!busy || !stats?.unpaid_registered} onClick={remind}>
          {busy === "remind" ? "Sending…" : "Send fee reminder"}
        </button>
      </section>

      <section className="card">
        <h3 className="row"><Megaphone size={18} /> Announcement</h3>
        <form className="form" onSubmit={send}>
          <label>Send to
            <select value={f.audience} onChange={set("audience")}>
              <option value="all">All students</option>
              <option value="unpaid">Students with fee pending</option>
              <option value="bus" disabled={!plan}>Riders of one bus (today's plan)</option>
            </select>
          </label>
          {f.audience === "bus" && (
            <label>Bus
              <select value={f.bus_id} onChange={set("bus_id")} required>
                <option value="">Choose a bus…</option>
                {plan?.routes.map((r) => <option key={r.bus_id} value={r.bus_id}>{r.bus_number} · {r.load} riders</option>)}
              </select>
            </label>
          )}
          <label>Title<input value={f.title} onChange={set("title")} maxLength={80} placeholder="e.g. Bus 3 running 10 min late" required /></label>
          <label>Message<textarea rows={3} value={f.body} onChange={set("body")} maxLength={500} required /></label>
          <button className="btn primary" disabled={!!busy}>{busy === "send" ? "Sending…" : "Send announcement"}</button>
        </form>
        {msg.text && <div className={`alert ${msg.ok ? "info" : "error"}`}>{msg.text}</div>}
      </section>

      <section className="card">
        <h3>Sent</h3>
        {!stats?.history.length ? <p className="muted">Nothing sent yet.</p> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>When</th><th>Message</th><th>To</th><th>Read</th></tr></thead>
              <tbody>
                {stats.history.map((h) => (
                  <tr key={h.id}>
                    <td className="small">{fmtDateTime(h.created_at)}</td>
                    <td><strong>{h.title}</strong><div className="small muted">{h.body}</div></td>
                    <td className="small">{h.audience} ({h.sent_count})</td>
                    <td className="small">{h.read}/{h.sent_count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
