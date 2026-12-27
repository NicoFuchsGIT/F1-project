/** Farben aus dem Stylesheet für Zeichenflächen, die CSS nicht selbst lesen können. */
export function readColors() {
  const style = getComputedStyle(document.documentElement);
  const colors = {};
  for (const name of ["panel", "line", "ink", "ink-2", "asphalt", "even", "a", "b"]) {
    colors[name] = style.getPropertyValue(`--${name}`).trim();
  }
  colors.cars = [colors.a, colors.b];
  return colors;
}

export function onThemeChange(callback) {
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", callback);
}

/** Passt die Auflösung an den Bildschirm an und liefert die Größe in CSS-Pixeln. */
export function fitCanvas(canvas) {
  const ratio = devicePixelRatio || 1;
  const [width, height] = [canvas.clientWidth, canvas.clientHeight];
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  return [width, height];
}
