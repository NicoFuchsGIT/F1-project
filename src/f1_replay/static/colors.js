/**
 * Macht aus zwei Teamfarben ein Paar, das auf dem jeweiligen Untergrund lesbar ist und
 * sich klar unterscheidet, auch bei Rot-Grün-Schwäche. Gerechnet wird in OKLCH: Dort
 * lässt sich die Helligkeit ändern, ohne dass der Farbton kippt.
 */

const CONTRAST = 3; // Mindestkontrast zum Untergrund (WCAG)
const APART = 15; // Farbabstand, ab dem zwei Farben auf den ersten Blick verschieden sind
const APART_COLOR_BLIND = 8;
const STEP = 0.01;
const RANGE = [0.26, 0.93]; // Helligkeit; darüber und darunter wirkt alles weiß oder schwarz
const SHIFT = 0.2; // Unterschied der Helligkeit bei gleicher Teamfarbe

// Machado u. a. 2009, volle Ausprägung, für lineares RGB
const PROTAN = [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]];
const DEUTAN = [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.01182, 0.04294, 0.968881]];

/**
 * Farben für Auto A und B auf ``surface``. A behält die Teamfarbe, soweit sie lesbar ist.
 * Sind beide zu ähnlich, wird B heller oder dunkler; ``shift`` ist dann 1 oder -1.
 */
export function distinguish(teamColors, surface, contrast = CONTRAST) {
  const [a, b] = teamColors.map((color) => readable(color, surface, contrast));
  if (apart(a, b)) return { colors: [a, b], shift: 0 };
  const fits = (color) => apart(a, color) && ratio(color, surface) >= contrast;
  const options = [1, -1]
    .map((shift) => ({ colors: [a, move(b, shift, fits, a === b ? SHIFT : STEP)], shift }))
    .filter(({ colors }) => colors[1])
    // Die kräftigere Variante sieht noch am ehesten nach dem Team aus.
    .sort((p, q) => toOklch(q.colors[1])[1] - toOklch(p.colors[1])[1]);
  return options[0] ?? { colors: [a, b], shift: 0 };
}

/** Lack für beide Autos. Wird B in den Diagrammen heller oder dunkler, dann auch sein Lack. */
export function paints(liveries, shift) {
  const [a, b] = liveries;
  if (!shift || apart(a.main, b.main)) return liveries;
  const differs = (color) => apart(a.main, color);
  const least = a.main === b.main ? SHIFT : STEP;
  const main = move(b.main, shift, differs, least) ?? move(b.main, -shift, differs, least) ?? b.main;
  return [a, { ...b, main }];
}

function readable(color, surface, contrast) {
  if (ratio(color, surface) >= contrast) return color;
  const enough = (candidate) => ratio(candidate, surface) >= contrast;
  return move(color, luminance(surface) > 0.18 ? -1 : 1, enough, STEP) ?? color;
}

/** Nächste hellere (1) oder dunklere (-1) Farbe desselben Tons, die ``accept`` erfüllt. */
function move(color, direction, accept, least) {
  const [lightness, chroma, hue] = toOklch(color);
  for (let l = lightness + direction * least; l >= RANGE[0] && l <= RANGE[1]; l += direction * STEP) {
    const candidate = fromOklch(l, chroma, hue);
    if (accept(candidate)) return candidate;
  }
  return null;
}

function apart(a, b) {
  const [p, q] = [linear(a), linear(b)];
  if (distance(p, q) < APART) return false;
  return [PROTAN, DEUTAN].every((matrix) => distance(times(matrix, p), times(matrix, q)) >= APART_COLOR_BLIND);
}

// -- Farbräume --------------------------------------------------------------------------

const times = (matrix, v) => matrix.map((row) => row.reduce((sum, factor, i) => sum + factor * v[i], 0));

/** "#rrggbb" als lineares RGB. */
function linear(hex) {
  return [1, 3, 5].map((i) => {
    const v = parseInt(hex.slice(i, i + 2), 16) / 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  });
}

function toHex(rgb) {
  const channel = (v) => {
    const c = Math.min(Math.max(v, 0), 1);
    const encoded = c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055;
    return Math.round(encoded * 255).toString(16).padStart(2, "0");
  };
  return `#${rgb.map(channel).join("")}`;
}

function luminance(hex) {
  const [r, g, b] = linear(hex);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function ratio(a, b) {
  const [dark, light] = [luminance(a), luminance(b)].sort((x, y) => x - y);
  return (light + 0.05) / (dark + 0.05);
}

function oklab(rgb) {
  const [l, m, s] = times(
    [[0.4122214708, 0.5363325363, 0.0514459929], [0.2119034982, 0.6806995451, 0.1073969566], [0.0883024619, 0.2817188376, 0.6299787005]],
    rgb,
  ).map(Math.cbrt);
  return times(
    [[0.2104542553, 0.793617785, -0.0040720468], [1.9779984951, -2.428592205, 0.4505937099], [0.0259040371, 0.7827717662, -0.808675766]],
    [l, m, s],
  );
}

const distance = (p, q) => {
  const [a, b] = [oklab(p), oklab(q)];
  return 100 * Math.hypot(...a.map((v, i) => v - b[i]));
};

function toOklch(hex) {
  const [l, a, b] = oklab(linear(hex));
  return [l, Math.hypot(a, b), Math.atan2(b, a)];
}

/** Gibt es die Farbe so kräftig nicht, wird sie blasser, bis der Bildschirm sie zeigen kann. */
function fromOklch(lightness, chroma, hue) {
  for (let c = chroma; ; c = Math.max(c - 0.005, 0)) {
    const lms = times(
      [[1, 0.3963377774, 0.2158037573], [1, -0.1055613458, -0.0638541728], [1, -0.0894841775, -1.291485548]],
      [lightness, c * Math.cos(hue), c * Math.sin(hue)],
    ).map((v) => v ** 3);
    const rgb = times(
      [[4.0767416621, -3.3077115913, 0.2309699292], [-1.2684380046, 2.6097574011, -0.3413193965], [-0.0041960863, -0.7034186147, 1.707614701]],
      lms,
    );
    if (c === 0 || rgb.every((v) => v >= -0.0005 && v <= 1.0005)) return toHex(rgb);
  }
}
