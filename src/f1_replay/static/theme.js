import { distinguish, paints } from "./colors.js";

const ASPHALT = "#4b4f54"; // Fahrbahn der 3D-Strecke, unabhängig von hell und dunkel
const dark = matchMedia("(prefers-color-scheme: dark)");
const listeners = [];
let pair = null; // Lackierungen der beiden Autos
let shift = 0; // siehe ``distinguish``

/** Ab jetzt gelten diese Teamfarben, in CSS als --a und --b. */
export function setLiveries(liveries) {
  pair = liveries;
  apply();
}

/** Farben, in denen zwei Teams in Schildern und Diagrammen stehen. */
export function teamColors(liveries) {
  return distinguish(liveries.map(({ main }) => main), variable("panel"));
}

function apply() {
  if (!pair) return;
  const chosen = teamColors(pair);
  shift = chosen.shift;
  chosen.colors.forEach((color, k) => document.documentElement.style.setProperty(`--${"ab"[k]}`, color));
}

const variable = (name) => getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim();

/** Farben für Zeichenflächen, die CSS nicht selbst lesen können. */
export function readColors() {
  const colors = {};
  for (const name of ["panel", "line", "ink", "ink-2", "asphalt", "a", "b"]) colors[name] = variable(name);
  colors.cars = [colors.a, colors.b];
  if (pair) {
    colors.paint = paints(pair, shift);
    colors.road = distinguish(pair.map(({ main }) => main), ASPHALT, 1.8).colors;
  }
  return colors;
}

/** Ruft ``callback`` nach jedem Wechsel zwischen hell und dunkel, wenn alle Farben stehen. */
export function onThemeChange(callback) {
  listeners.push(callback);
}
dark.addEventListener("change", () => {
  apply();
  listeners.forEach((callback) => callback());
});

/** Passt die Auflösung an den Bildschirm an und liefert die Größe in CSS-Pixeln. */
export function fitCanvas(canvas) {
  const ratio = devicePixelRatio || 1;
  const [width, height] = [canvas.clientWidth, canvas.clientHeight];
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  return [width, height];
}
