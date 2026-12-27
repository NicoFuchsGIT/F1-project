const digits = (value, n) =>
  value.toLocaleString("de-DE", { minimumFractionDigits: n, maximumFractionDigits: n });

/** 83.274 -> "1:23,274" */
export function lapTime(seconds, n = 3) {
  const scale = 10 ** n;
  const total = Math.round(Math.max(seconds, 0) * scale);
  const minutes = Math.floor(total / (60 * scale));
  const rest = (total - minutes * 60 * scale) / scale;
  return `${minutes}:${rest < 10 ? "0" : ""}${digits(rest, n)}`;
}

/** Uhr im Replay. Vor der Ziellinie zählt sie rückwärts auf null. */
export const clock = (t) => (t <= -0.05 ? "−" : "") + lapTime(Math.abs(t), 1);

export const seconds = (value, n = 3) => digits(value, n);
export const signed = (value, n = 3) => (value > 0 ? "+" : value < 0 ? "−" : "±") + digits(Math.abs(value), n);
export const metres = (value) => `${Math.round(value).toLocaleString("de-DE")} m`;
export const km = (value) => `${digits(value / 1000, value % 1000 ? 1 : 0)} km`;

const TYRES = { SOFT: "Soft", MEDIUM: "Medium", HARD: "Hard", INTERMEDIATE: "Intermediate", WET: "Wet" };
export const tyre = (compound) => TYRES[compound] ?? null;

export function element(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key in node) node[key] = value;
    else node.setAttribute(key, value);
  }
  node.append(...children);
  return node;
}
