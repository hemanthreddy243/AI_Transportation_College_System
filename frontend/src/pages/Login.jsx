import { useState } from "react";
import { Link } from "react-router-dom";
import { api, auth } from "../api.js";
import AuthLayout from "../components/AuthLayout.jsx";
import { LogIn } from "lucide-react";

export default function Login({ onLoggedIn }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setError(""); setBusy(true);
    try {
      const { token } = await api("/auth/login", { method: "POST", body: { username, password } });
      auth.set(token);
      await onLoggedIn();
    } catch (err) { setError(err.message); } finally { setBusy(false); }
  };

  return (
    <AuthLayout>
      <h1>Welcome back</h1>
      <p className="muted">Log in with your college Student ID, or your staff username.</p>
      <form onSubmit={submit} className="form">
        <label>Student ID / Username
          <input value={username} onChange={(e) => setUsername(e.target.value)} autoFocus required />
        </label>
        <label>Password
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        </label>
        {error && <div className="alert error">{error}</div>}
        <button className="btn primary lg block" disabled={busy}><LogIn size={17} /> {busy ? "Logging in…" : "Log in"}</button>
      </form>
      <p className="muted small">New student? <Link to="/register">Register with your Student ID</Link></p>
      <details className="demo-box">
        <summary>Demo accounts</summary>
        <div style={{ marginTop: 6 }}>admin / admin123 · driver1 … driver10 / driver123 · pre-registered students / student123</div>
      </details>
      <p className="small muted" style={{ marginTop: 18 }}><a href="/privacy.html">Privacy policy</a></p>
    </AuthLayout>
  );
}
