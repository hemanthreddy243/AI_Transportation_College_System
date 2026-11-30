import { useEffect, useRef, useState } from "react";
import { Bell as BellIcon, BellRing, BusFront, CreditCard, Megaphone } from "lucide-react";
import { api, auth, fmtDateTime } from "../api.js";

const ICONS = { fee_reminder: CreditCard, announcement: Megaphone, bus_arrival: BusFront };
const KindIcon = ({ kind }) => { const I = ICONS[kind] || BellIcon; return <I size={16} />; };

function urlBase64ToUint8Array(base64) {
  const pad = "=".repeat((4 - (base64.length % 4)) % 4);
  const raw = atob((base64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from([...raw].map((c) => c.charCodeAt(0)));
}

export function pushSupported() {
  return "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
}

/** Turns on phone notifications (Web Push) for this browser / installed app. */
export async function enablePush() {
  if (!pushSupported()) throw new Error("This browser can't receive notifications. Use Chrome, or install the app from the browser menu.");
  const { public_key: key } = await api("/push/key");
  if (!key) throw new Error("Phone notifications aren't set up on this server yet.");
  const perm = await Notification.requestPermission();
  if (perm !== "granted") throw new Error("Notifications are blocked. Allow them in your browser's site settings.");
  const reg = await navigator.serviceWorker.ready;
  let sub;
  try {
    sub = (await reg.pushManager.getSubscription())
      || (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlBase64ToUint8Array(key) }));
  } catch {
    throw new Error("This browser couldn't turn on notifications (private/incognito windows can't). Open the app in a normal Chrome window or install it, then try again.");
  }
  const json = sub.toJSON();
  await api("/me/push/subscribe", { method: "POST", body: { endpoint: json.endpoint, keys: json.keys } });
}

export async function pushEnabled() {
  if (!pushSupported() || Notification.permission !== "granted") return false;
  const reg = await navigator.serviceWorker.getRegistration();
  return Boolean(reg && (await reg.pushManager.getSubscription()));
}

/** Bell with unread count, inbox dropdown, and a pop-up toast when something new arrives. */
export default function Bell() {
  const [data, setData] = useState({ unread: 0, items: [] });
  const [open, setOpen] = useState(false);
  const [toast, setToast] = useState(null);
  const [push, setPush] = useState(false);
  const [msg, setMsg] = useState("");
  const toastTimer = useRef(null);

  const load = () => api("/me/notifications").then(setData).catch(() => {});

  useEffect(() => {
    load();
    pushEnabled().then(setPush);
    const poll = setInterval(load, 60000);
    // live channel: new notifications appear instantly while the app is open
    let ws, retry, closed = false;
    const connect = () => {
      const proto = window.location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${window.location.host}/api/ws/me?token=${encodeURIComponent(auth.token || "")}`);
      ws.onmessage = (e) => {
        const m = JSON.parse(e.data);
        if (m.type !== "notification") return;
        setData((d) => ({ unread: d.unread + 1, items: [m.data, ...d.items].slice(0, 50) }));
        setToast(m.data);
        clearTimeout(toastTimer.current);
        toastTimer.current = setTimeout(() => setToast(null), 8000);
      };
      ws.onclose = (e) => { if (!closed && e.code !== 4403) retry = setTimeout(connect, 5000); };
    };
    connect();
    return () => { closed = true; clearInterval(poll); clearTimeout(retry); ws?.close(); };
  }, []);

  const markAll = async () => { await api("/me/notifications/read", { method: "POST", body: {} }); load(); };
  const turnOnPush = async () => {
    setMsg("");
    try { await enablePush(); setPush(true); setMsg("Done. You'll get notifications on this device even when the app is closed."); }
    catch (e) { setMsg(e.message); }
  };

  return (
    <>
      <button className="btn ghost bell" aria-label={`Notifications (${data.unread} unread)`}
        onClick={() => { setOpen(!open); if (!open && data.unread) markAll(); }}>
        <BellIcon size={18} />{data.unread > 0 && <span className="bell-count">{data.unread > 9 ? "9+" : data.unread}</span>}
      </button>
      {open && (
        <div className="notif-panel card" role="dialog" aria-label="Notifications">
          <div className="row between"><strong>Notifications</strong>
            <button className="btn small ghost" onClick={() => setOpen(false)}>Close</button></div>
          {!push && pushSupported() && (
            <div className="alert info small">
              Get alerts like "your bus is 20 min away" even when the app is closed.
              <div><button className="btn small primary" style={{ marginTop: 6 }} onClick={turnOnPush}><BellRing size={15} /> Get notifications on this phone</button></div>
            </div>
          )}
          {msg && <div className="small muted">{msg}</div>}
          {data.items.length === 0 ? <p className="muted small">No notifications yet.</p> : (
            <ul className="notif-list">
              {data.items.map((n) => (
                <li key={n.id} className={n.read_at ? "" : "unread"}>
                  <span className="notif-icon"><KindIcon kind={n.kind} /></span>
                  <div><div className="notif-title">{n.title}</div><div className="small">{n.body}</div>
                    <div className="muted small">{fmtDateTime(n.created_at)}</div></div>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {toast && (
        <div className="toast card" role="status" onClick={() => { setToast(null); setOpen(true); }}>
          <span className="notif-icon"><KindIcon kind={toast.kind} /></span>
          <div><div className="notif-title">{toast.title}</div><div className="small">{toast.body}</div></div>
        </div>
      )}
    </>
  );
}

// ---------------------------------------------------------------- Android app (Firebase Cloud Messaging)
import { Capacitor, registerPlugin } from "@capacitor/core";

const PushNotifications = registerPlugin("PushNotifications");
let listenersAdded = false;

/**
 * In the Android app: ask for notification permission and send the device's Firebase token to the server.
 * Does nothing in a browser, in an APK built without Firebase, or when the server has no Firebase key.
 */
export async function registerAppPush() {
  if (!Capacitor.isNativePlatform() || !Capacitor.isPluginAvailable("PushNotifications")) return;
  try {
    const { fcm } = await api("/push/key");
    if (!fcm) return;
    await PushNotifications.createChannel({ id: "smartbus", name: "Smart Bus", description: "Bus alerts, fees and announcements", importance: 5 });
    let perm = await PushNotifications.checkPermissions();
    if (perm.receive === "prompt") perm = await PushNotifications.requestPermissions();
    if (perm.receive !== "granted") return;
    if (!listenersAdded) {          // attach once, before register(), so the token event is never missed
      listenersAdded = true;
      await PushNotifications.addListener("registration", ({ value }) =>
        api("/me/push/fcm-token", { method: "POST", body: { token: value } }).catch(() => {}));
      await PushNotifications.addListener("registrationError", (e) => console.warn("Push registration failed", e?.error));
      await PushNotifications.addListener("pushNotificationActionPerformed", (a) => {
        const url = a.notification?.data?.url;
        if (url && url !== window.location.pathname) window.location.href = url;
      });
    }
    await PushNotifications.register();
  } catch { /* push is optional: never break the app */ }
}
