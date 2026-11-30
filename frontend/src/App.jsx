import { useEffect, useState } from "react";
import { Navigate, Route, Routes, useNavigate } from "react-router-dom";
import { api, auth } from "./api.js";
import Login from "./pages/Login.jsx";
import Register from "./pages/Register.jsx";
import StudentHome from "./pages/StudentHome.jsx";
import AdminHome from "./pages/AdminHome.jsx";
import DriverHome from "./pages/DriverHome.jsx";
import Bell, { registerAppPush } from "./components/Notifications.jsx";
import { BusFront, Download, LogOut, Moon, Sun } from "lucide-react";
import { useTheme } from "./theme.js";

const initials = (name = "") => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase();

// Shows an "Install app" button when the browser offers to install the PWA (Android Chrome/Edge, desktop).
function useInstallPrompt() {
  const [evt, setEvt] = useState(null);
  useEffect(() => {
    const onPrompt = (e) => { e.preventDefault(); setEvt(e); };
    const onInstalled = () => setEvt(null);
    window.addEventListener("beforeinstallprompt", onPrompt);
    window.addEventListener("appinstalled", onInstalled);
    return () => { window.removeEventListener("beforeinstallprompt", onPrompt); window.removeEventListener("appinstalled", onInstalled); };
  }, []);
  const install = async () => { evt.prompt(); await evt.userChoice; setEvt(null); };
  return evt ? install : null;
}

export default function App() {
  const [me, setMe] = useState(null);
  const [loading, setLoading] = useState(Boolean(auth.token));
  const navigate = useNavigate();
  const install = useInstallPrompt();
  const [theme, toggleTheme] = useTheme();

  const loadMe = async () => {
    if (!auth.token) { setMe(null); setLoading(false); return; }
    try { setMe(await api("/me")); } catch { setMe(null); } finally { setLoading(false); }
  };

  useEffect(() => { loadMe(); }, []);
  useEffect(() => { if (me) registerAppPush(); }, [me?.username]); // Android app: Firebase push

  const onLoggedIn = async () => { setLoading(true); await loadMe(); navigate("/"); };
  const logout = () => { auth.clear(); setMe(null); navigate("/login"); };

  if (loading) return <div className="center"><div className="spinner" /></div>;

  const home = me?.role === "admin" ? <AdminHome me={me} />
    : me?.role === "driver" ? <DriverHome me={me} />
    : me ? <StudentHome me={me} /> : <Navigate to="/login" />;

  return (
    <>
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark"><BusFront size={18} strokeWidth={2.2} /></span>
          Smart Bus <span className="brand-sub">College Transport</span>
        </div>
        <div className="topbar-right">
          <button className="btn ghost small icon-btn" onClick={toggleTheme}
            aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
            title={theme === "dark" ? "Light theme" : "Dark theme"}>
            {theme === "dark" ? <Sun size={17} /> : <Moon size={17} />}
          </button>
          {install && <button className="btn small" onClick={install}><Download size={15} /> <span className="hide-sm">Install app</span></button>}
          {me && (
            <>
              <Bell />
              <div className="user-chip" title={`${me.name} (${me.role})`}>
                <span className="avatar">{initials(me.name)}</span>
                <span className="who"><b>{me.name}</b><span>{me.role}</span></span>
              </div>
              <button className="btn ghost small" onClick={logout} aria-label="Log out" title="Log out"><LogOut size={16} /></button>
            </>
          )}
        </div>
      </header>
      <main className="container">
        <Routes>
          <Route path="/login" element={me ? <Navigate to="/" /> : <Login onLoggedIn={onLoggedIn} />} />
          <Route path="/register" element={me ? <Navigate to="/" /> : <Register onLoggedIn={onLoggedIn} />} />
          <Route path="/*" element={home} />
        </Routes>
      </main>
    </>
  );
}
