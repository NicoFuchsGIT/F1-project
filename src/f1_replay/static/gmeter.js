import { fitCanvas, onThemeChange, readColors } from "./theme.js";

const RANGE = 6; // g am äußeren Ring
const RINGS = [2, 4, 6];
const MARGIN = 17; // Platz für die Beschriftung
const TRAIL = 1.2; // Sekunden

/**
 * Kreis mit den Kräften beider Autos: oben Beschleunigen, unten Bremsen, seitlich
 * Kurven. Die blassen Punkte zeigen die ganze Runde, also wie weit jeder ans Limit geht.
 */
export class GMeter {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.colors = readColors();
    this.cloud = document.createElement("canvas");
    new ResizeObserver(() => this.resize()).observe(canvas);
    onThemeChange(() => {
      this.colors = readColors();
      this.resize();
    });
  }

  /** ``laps``: je Auto alle [quer, längs]-Paare seiner Runde. */
  load(laps) {
    this.laps = laps;
    this.colors = readColors();
    this.resize();
  }

  resize() {
    [this.width, this.height] = fitCanvas(this.canvas);
    if (!this.laps || !this.width) return;
    this.radius = Math.min(this.width, this.height) / 2 - MARGIN;
    this.drawBackground();
    if (this.last) this.draw(...this.last);
  }

  at(lateral, long) {
    // Linkskurve heißt: Die Beschleunigung zeigt nach links.
    const scale = this.radius / RANGE;
    const size = Math.hypot(lateral, long);
    const limit = size > RANGE ? RANGE / size : 1;
    return [this.width / 2 - lateral * limit * scale, this.height / 2 - long * limit * scale];
  }

  /** Ringe und Punktwolke ändern sich beim Abspielen nicht und werden nur einmal gemalt. */
  drawBackground() {
    this.cloud.width = this.canvas.width;
    this.cloud.height = this.canvas.height;
    const ctx = this.cloud.getContext("2d");
    const ratio = devicePixelRatio || 1;
    ctx.scale(ratio, ratio);
    const [cx, cy] = [this.width / 2, this.height / 2];
    ctx.strokeStyle = this.colors.line;
    ctx.lineWidth = 1;
    for (const ring of RINGS) {
      ctx.beginPath();
      ctx.arc(cx, cy, (ring / RANGE) * this.radius, 0, 7);
      ctx.stroke();
    }
    ctx.beginPath();
    ctx.moveTo(cx - this.radius, cy);
    ctx.lineTo(cx + this.radius, cy);
    ctx.moveTo(cx, cy - this.radius);
    ctx.lineTo(cx, cy + this.radius);
    ctx.stroke();

    ctx.globalAlpha = 0.28;
    this.laps.forEach((points, k) => {
      ctx.fillStyle = this.colors.cars[k];
      for (const [lateral, long] of points) {
        const [x, y] = this.at(lateral, long);
        ctx.fillRect(x - 1, y - 1, 2, 2);
      }
    });
    ctx.globalAlpha = 1;

    ctx.fillStyle = this.colors["ink-2"];
    ctx.font = "11px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("Beschleunigen", cx, cy - this.radius - 9);
    ctx.fillText("Bremsen", cx, cy + this.radius + 9);
    for (const [side, label] of [[-1, "links"], [1, "rechts"]]) {
      ctx.save();
      ctx.translate(cx + side * (this.radius + 9), cy);
      ctx.rotate((side * Math.PI) / 2);
      ctx.fillText(label, 0, 0);
      ctx.restore();
    }
    ctx.textAlign = "left";
    for (const ring of RINGS) {
      const d = (ring / RANGE) * this.radius * Math.SQRT1_2;
      ctx.fillText(ring === RANGE ? `${ring} g` : ring, cx + d + 2, cy - d - 5);
    }
  }

  draw(scene, t) {
    this.last = [scene, t];
    if (!this.laps || !this.width) return;
    const { ctx } = this;
    const ratio = devicePixelRatio || 1;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
    ctx.drawImage(this.cloud, 0, 0);
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    for (const k of [1, 0]) {
      ctx.beginPath();
      const steps = 12;
      for (let i = steps; i >= 0; i--) {
        const { gLat, gLong } = scene.car(k, Math.max(t - (i / steps) * TRAIL, scene.start));
        ctx.lineTo(...this.at(gLat, gLong));
      }
      ctx.strokeStyle = this.colors.cars[k];
      ctx.lineWidth = 2;
      ctx.lineJoin = "round";
      ctx.stroke();
    }
    for (const k of [1, 0]) {
      const { gLat, gLong } = scene.car(k, t);
      const [x, y] = this.at(gLat, gLong);
      // B ist etwas größer und bleibt als Ring sichtbar, wenn A genau darüber liegt.
      const size = k ? 8 : 5;
      for (const [radius, color] of [[size + 2, this.colors.panel], [size, this.colors.cars[k]]]) {
        ctx.beginPath();
        ctx.arc(x, y, radius, 0, 7);
        ctx.fillStyle = color;
        ctx.fill();
      }
    }
  }
}
