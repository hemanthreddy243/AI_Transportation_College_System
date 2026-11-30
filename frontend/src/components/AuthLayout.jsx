import { BellRing, CreditCard, MapPinned, Route } from "lucide-react";

const POINTS = [
  { icon: Route, text: "Routes planned every day from real demand: fewer buses, every student seated." },
  { icon: MapPinned, text: "Live bus tracking with an arrival time for your stop." },
  { icon: BellRing, text: "An alert about 20 minutes before your bus reaches you." },
  { icon: CreditCard, text: "Pay your transport fee securely and get an instant receipt." },
];

/** Split layout for login/register: brand panel on the left, form on the right. */
export default function AuthLayout({ children }) {
  return (
    <div className="auth-shell">
      <aside className="auth-brand">
        <div>
          <div className="eyebrow" style={{ color: "#bfdbfe" }}>College Transport</div>
          <h1>Smarter college buses, planned around real riders.</h1>
          <p>Book your seat each evening and know exactly when your bus will arrive.</p>
          <ul className="auth-points">
            {POINTS.map(({ icon: Icon, text }) => (
              <li key={text}><Icon size={18} /> {text}</li>
            ))}
          </ul>
        </div>
        <p className="small auth-foot" style={{ margin: 0 }}>Secure sign-in · Your data stays with your college</p>
      </aside>
      <section className="auth-form">{children}</section>
    </div>
  );
}
