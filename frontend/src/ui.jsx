import { useRef } from "react";
import gsap from "gsap";
import { useGSAP } from "@gsap/react";

gsap.registerPlugin(useGSAP);

// ₹29,82,500: Indian grouping, whole rupees (every amount is computed by the API)
const INR = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
export const inr = (n) => INR.format(n);
export const day = (iso) => (iso ? new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : "");
export const longDate = (iso) =>
  iso ? new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "";
export const monthYear = (ym) =>
  ym ? new Date(`${ym}-01T00:00:00`).toLocaleDateString("en-IN", { month: "short", year: "numeric" }) : "";
const calm = () => typeof window === "undefined" || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

const PATHS = {
  check: "M5 12.5l4.5 4.5L19 7.5",
  x: "M7 7l10 10M17 7L7 17",
  alert: "M12 4l9 16H3L12 4zM12 10v4M12 17.5v.5",
  lock: "M7 11V8a5 5 0 0110 0v3M6 11h12v9H6z",
  memory: "M12 3l2.2 5.6L20 10l-4.6 3.6L17 20l-5-3.2L7 20l1.6-6.4L4 10l5.8-1.4z",
  flower: "M12 9a3 3 0 100 6 3 3 0 000-6zM12 2c2 2.5 2 5 0 7-2-2-2-4.5 0-7zM12 15c2 2 2 4.5 0 7-2-2.5-2-5 0-7zM2 12c2.5-2 5-2 7 0-2 2-4.5 2-7 0zM15 12c2-2 4.5-2 7 0-2.5 2-5 2-7 0z",
};

export function Icon({ name, size = 16 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="icon">
      <path d={PATHS[name]} />
    </svg>
  );
}

const STATUS_ICON = { over: "x", under: "check", risk: "alert" };

// Status is never colour alone: icon + words, so it reads in grayscale and for colour-blind users.
export function Status({ kind, children, big }) {
  return (
    <span className={`status ${kind}${big ? " big" : ""}`}>
      <Icon name={STATUS_ICON[kind]} size={big ? 20 : 14} /> {children}
    </span>
  );
}

// Where a memory-driven suggestion came from: quiet, but always visible.
export function Chip({ children, title }) {
  return (
    <span className="chip" title={title}>
      <Icon name="memory" size={12} /> {children}
    </span>
  );
}

export function Skeleton({ lines = 3 }) {
  return (
    <div className="skeleton-group" aria-busy="true" aria-label="Loading">
      {Array.from({ length: lines }, (_, i) => <div key={i} className="skeleton" style={{ width: `${92 - i * 17}%` }} />)}
    </div>
  );
}

// An amount that rolls to its new value (300 ms) and glows marigold when it changes.
export function Amount({ value, className = "" }) {
  const ref = useRef(null);
  const prev = useRef(null);
  useGSAP(() => {
    const el = ref.current;
    const from = prev.current;
    prev.current = value;
    if (from === null || from === value || calm()) {
      el.textContent = inr(value);
      return;
    }
    const o = { n: from };
    gsap.to(o, { n: value, duration: 0.3, ease: "power2.out", onUpdate: () => (el.textContent = inr(Math.round(o.n))) });
    gsap.fromTo(el, { backgroundColor: "rgba(232,163,61,0.35)" }, { backgroundColor: "rgba(232,163,61,0)", duration: 0.9 });
  }, { dependencies: [value], revertOnUpdate: true });
  return <span ref={ref} className={`num ${className}`} />;
}

// Slide a list's items in when `key` changes (the plan recomputed).
export function useStaggerIn(scope, key) {
  useGSAP(() => {
    if (calm() || !scope.current) return;
    gsap.from(".stagger", { y: 8, opacity: 0, duration: 0.3, stagger: 0.06, ease: "power2.out" });
  }, { scope, dependencies: [key], revertOnUpdate: true }); // a click mid-animation never leaves items faded
}

// Marigold petals from a button: the "plan approved and sent" moment.
export function celebrate(origin) {
  if (!origin || calm()) return;
  const r = origin.getBoundingClientRect();
  const colors = ["#E8A33D", "#F2C46D", "#D9822B", "#FBF8F3"];
  for (let i = 0; i < 22; i++) {
    const p = document.createElement("span");
    p.className = "petal";
    p.style.background = colors[i % colors.length];
    p.style.left = `${r.left + r.width / 2}px`;
    p.style.top = `${r.top + r.height / 2}px`;
    document.body.appendChild(p);
    const angle = (Math.PI * 2 * i) / 22 + Math.random() * 0.3;
    const dist = 60 + Math.random() * 80;
    gsap.timeline({ onComplete: () => p.remove() })
      .to(p, { x: Math.cos(angle) * dist, y: Math.sin(angle) * dist - 30, rotation: Math.random() * 360,
               duration: 0.5, ease: "power2.out" })
      .to(p, { y: `+=${70 + Math.random() * 40}`, opacity: 0, rotation: "+=120", duration: 0.8, ease: "power1.in" });
  }
}
