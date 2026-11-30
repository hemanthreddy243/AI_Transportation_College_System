import { useEffect, useState } from "react";

const KEY = "smartbus_theme"; // "light" | "dark"; missing = follow the device

function stored() {
  try { return localStorage.getItem(KEY); } catch { return null; }
}

function systemPrefersDark() {
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false;
}

/** The theme currently in effect ("light" or "dark"). */
export function currentTheme() {
  const t = stored();
  return t === "light" || t === "dark" ? t : systemPrefersDark() ? "dark" : "light";
}

export function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", theme === "dark" ? "#111827" : "#1d4ed8");
}

/** Light/dark switch state, remembered on this device. */
export function useTheme() {
  const [theme, setTheme] = useState(currentTheme);
  useEffect(() => { applyTheme(theme); }, [theme]);
  useEffect(() => {
    // follow the device until the user picks a theme
    const mq = window.matchMedia?.("(prefers-color-scheme: dark)");
    const onChange = () => { if (!stored()) setTheme(currentTheme()); };
    mq?.addEventListener?.("change", onChange);
    return () => mq?.removeEventListener?.("change", onChange);
  }, []);
  const toggle = () => {
    const next = theme === "dark" ? "light" : "dark";
    try { localStorage.setItem(KEY, next); } catch { /* storage blocked: still switch for this visit */ }
    setTheme(next);
  };
  return [theme, toggle];
}
