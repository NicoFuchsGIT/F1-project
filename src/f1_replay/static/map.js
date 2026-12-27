const CAR_LENGTH = 5.5; // Meter
const LANE = 2.6; // Meter, symbolischer Versatz von der Linie
const ROAD = 13; // Meter, symbolische Breite
const FOLLOW_SCALE = 8; // Pixel pro Meter in der Nahansicht
const FOLLOW_MIN_SCALE = 1.2; // so weit zoomt sie heraus, um das andere Auto zu zeigen

export class TrackMap {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.camera = "all";
    this.view = null;
    new ResizeObserver(() => this.resize()).observe(canvas);
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
      this.readColors();
      this.redraw();
    });
    this.readColors();
  }

  readColors() {
    const style = getComputedStyle(document.documentElement);
    this.colors = {};
    for (const name of ["panel", "line", "ink", "ink-2", "asphalt", "even", "a", "b"]) {
      this.colors[name] = style.getPropertyValue(`--${name}`).trim();
    }
    this.colors.cars = [this.colors.a, this.colors.b];
  }

  load(track, segments, cars) {
    this.track = track;
    this.codes = cars.map((car) => car.code);
    // Punkte je Abschnitt; jeder beginnt mit dem letzten Punkt des vorigen.
    const n = track.x.length;
    this.outline = [...track.x.keys()];
    this.segments = segments.map((segment) => {
      const first = Math.floor(segment.from / track.step);
      const last = Math.ceil(segment.to / track.step);
      const points = [];
      for (let i = first; i <= last; i++) points.push(i % n);
      return { points, faster: segment.faster };
    });
    this.view = null;
    this.resize();
  }

  setCamera(camera) {
    this.camera = camera;
  }

  resize() {
    const ratio = devicePixelRatio || 1;
    this.width = this.canvas.clientWidth;
    this.height = this.canvas.clientHeight;
    this.canvas.width = Math.round(this.width * ratio);
    this.canvas.height = Math.round(this.height * ratio);
    if (!this.track || !this.width) return;
    this.angle = bestAngle(this.track, this.width, this.height);
    this.overview = this.fit(this.width, this.height, 44);
    this.inset = this.fit(150, 110, 8);
    this.view = null;
    this.redraw();
  }

  /** Dreht Weltkoordinaten; y zeigt danach wie auf dem Bildschirm nach unten. */
  rotate(x, y) {
    const c = Math.cos(this.angle);
    const s = Math.sin(this.angle);
    return [x * c - y * s, -(x * s + y * c)];
  }

  fit(width, height, margin) {
    let [x0, x1, y0, y1] = [Infinity, -Infinity, Infinity, -Infinity];
    for (let i = 0; i < this.track.x.length; i++) {
      const [x, y] = this.rotate(this.track.x[i], this.track.y[i]);
      x0 = Math.min(x0, x);
      x1 = Math.max(x1, x);
      y0 = Math.min(y0, y);
      y1 = Math.max(y1, y);
    }
    const scale = Math.min((width - 2 * margin) / (x1 - x0), (height - 2 * margin) / (y1 - y0));
    return { cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, scale };
  }

  target(cars) {
    if (this.camera === "all") return this.overview;
    const [me, other] = this.camera === "0" ? cars : [cars[1], cars[0]];
    const [x, y] = this.rotate(me.x, me.y);
    const [ox, oy] = this.rotate(other.x, other.y);
    // Herauszoomen, solange das andere Auto dadurch ins Bild passt.
    const room = 0.42;
    const needed = Math.min(
      (this.width * room) / Math.max(Math.abs(ox - x), 1),
      (this.height * room) / Math.max(Math.abs(oy - y), 1),
    );
    const scale = needed < FOLLOW_MIN_SCALE ? FOLLOW_SCALE / 2 : Math.min(needed, FOLLOW_SCALE);
    return { cx: x, cy: y, scale };
  }

  /** ``elapsed`` in Sekunden Echtzeit steuert nur, wie weich die Kamera nachzieht. */
  draw(cars, elapsed = 0) {
    this.lastCars = cars;
    if (!this.track || !this.width) return;
    const goal = this.target(cars);
    if (!this.view || (this.camera !== "all" && this.following === this.camera)) {
      // Dem Auto fest folgen, nur der Zoom zieht weich nach.
      const from = this.view ?? goal;
      const k = 1 - Math.exp(-elapsed * 4);
      this.view = { cx: goal.cx, cy: goal.cy, scale: from.scale + (goal.scale - from.scale) * k };
    } else {
      const k = elapsed ? 1 - Math.exp(-elapsed * 9) : 1;
      this.view = {
        cx: this.view.cx + (goal.cx - this.view.cx) * k,
        cy: this.view.cy + (goal.cy - this.view.cy) * k,
        scale: this.view.scale * (goal.scale / this.view.scale) ** k,
      };
      const near = Math.hypot(goal.cx - this.view.cx, goal.cy - this.view.cy) * this.view.scale < 3;
      this.following = near ? this.camera : null;
    }

    const { ctx } = this;
    const ratio = devicePixelRatio || 1;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, this.width, this.height);
    this.drawTrack(this.view, this.width / 2, this.height / 2);
    // Das folgende Auto liegt oben, sonst Auto A.
    const order = this.camera === "1" ? [0, 1] : [1, 0];
    const placed = order.map((k) => this.drawCar(cars[k], k));
    this.drawLabels(placed);
    if (this.camera !== "all") this.drawInset(cars);
  }

  redraw() {
    if (this.lastCars) this.draw(this.lastCars);
  }

  project(view, x, y, ox, oy) {
    const [rx, ry] = this.rotate(x, y);
    return [(rx - view.cx) * view.scale + ox, (ry - view.cy) * view.scale + oy];
  }

  trace(points, view, ox, oy) {
    const { ctx, track } = this;
    ctx.beginPath();
    points.forEach((p, i) => {
      const [x, y] = this.project(view, track.x[p], track.y[p], ox, oy);
      if (i) ctx.lineTo(x, y);
      else ctx.moveTo(x, y);
    });
  }

  drawTrack(view, ox, oy) {
    const { ctx, colors } = this;
    const road = Math.max(ROAD * view.scale, 13);
    ctx.lineJoin = "round";
    ctx.lineCap = "butt";
    this.trace(this.outline, view, ox, oy);
    ctx.closePath();
    ctx.strokeStyle = colors.asphalt;
    ctx.lineWidth = road;
    ctx.stroke();
    ctx.lineWidth = Math.max(road * 0.16, 4);
    for (const { points, faster } of this.segments) {
      this.trace(points, view, ox, oy);
      ctx.strokeStyle = faster === null ? colors.even : colors.cars[faster];
      ctx.stroke();
    }
    this.drawLine(view, ox, oy, 0, road, "Ziel");
    this.track.sectors?.forEach((s, i) => this.drawLine(view, ox, oy, s, road, `S${i + 2}`));
  }

  /** Querstrich mit Beschriftung: Ziellinie oder Beginn eines Sektors. */
  drawLine(view, ox, oy, distance, road, label) {
    const { ctx, colors, track } = this;
    const n = track.x.length;
    const i = Math.round(distance / track.step) % n;
    const [x0, y0] = this.project(view, track.x[(i + n - 2) % n], track.y[(i + n - 2) % n], ox, oy);
    const [x1, y1] = this.project(view, track.x[(i + 2) % n], track.y[(i + 2) % n], ox, oy);
    const [x, y] = [(x0 + x1) / 2, (y0 + y1) / 2];
    const length = Math.hypot(x1 - x0, y1 - y0) || 1;
    const [nx, ny] = [-(y1 - y0) / length, (x1 - x0) / length];
    const half = road / 2 + 4;
    ctx.strokeStyle = colors.ink;
    ctx.lineWidth = distance ? 1.5 : 3;
    ctx.beginPath();
    ctx.moveTo(x - nx * half, y - ny * half);
    ctx.lineTo(x + nx * half, y + ny * half);
    ctx.stroke();
    ctx.fillStyle = colors["ink-2"];
    ctx.font = "12px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    // Nach außen beschriften, weg von der Mitte der Strecke.
    const [mx, my] = [(this.overview.cx - view.cx) * view.scale + ox, (this.overview.cy - view.cy) * view.scale + oy];
    const side = (x - mx) * nx + (y - my) * ny >= 0 ? 1 : -1;
    ctx.fillText(label, x + nx * side * (half + 15), y + ny * side * (half + 10));
  }

  drawCar(car, k) {
    const { ctx, colors, view } = this;
    const [x, y] = this.project(view, car.x, car.y, this.width / 2, this.height / 2);
    const heading = -(car.heading + this.angle);
    // Auto A fährt links, Auto B rechts der Linie, damit sich nichts verdeckt.
    const side = k === 0 ? 1 : -1;
    const lane = Math.max(LANE * view.scale, 5) * side;
    const px = x + Math.sin(heading) * lane;
    const py = y - Math.cos(heading) * lane;
    ctx.save();
    ctx.translate(px, py);
    ctx.rotate(heading);
    const length = CAR_LENGTH * view.scale;
    if (length < 14) {
      ctx.beginPath();
      ctx.arc(0, 0, 9, 0, 7);
      ctx.fillStyle = colors.panel;
      ctx.fill();
      ctx.beginPath();
      ctx.arc(0, 0, 7, 0, 7);
      ctx.fillStyle = colors.cars[k];
      ctx.fill();
    } else {
      drawFormulaCar(ctx, view.scale, colors.cars[k], colors);
    }
    ctx.restore();
    return { k, x: px, y: py, nx: Math.sin(heading) * side, ny: -Math.cos(heading) * side };
  }

  drawLabels(placed) {
    const { ctx, colors } = this;
    ctx.font = "600 13px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    for (const { k, x, y, nx, ny } of placed) {
      const reach = Math.max(1.2 * this.view.scale, 8) + 20;
      const width = ctx.measureText(this.codes[k]).width + 12;
      // Neben dem Auto, aber nie über den Rand hinaus.
      const inside = (v, half, size) => Math.min(Math.max(v, half + 2), size - half - 2);
      const lx = inside(x + nx * (reach + width / 2 - 14), width / 2, this.width);
      const ly = inside(y + ny * reach, 10, this.height);
      ctx.fillStyle = colors.panel;
      ctx.strokeStyle = colors.cars[k];
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.roundRect(lx - width / 2, ly - 10, width, 20, 5);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = colors.ink;
      ctx.fillText(this.codes[k], lx, ly + 0.5);
    }
  }

  drawInset(cars) {
    const { ctx, colors } = this;
    const [w, h] = [150, 110];
    const [left, top] = [0, this.height - h];
    ctx.fillStyle = colors.panel;
    ctx.strokeStyle = colors.line;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.roundRect(left + 0.5, top - 0.5, w, h, 6);
    ctx.fill();
    ctx.stroke();
    const [ox, oy] = [left + w / 2, top + h / 2];
    this.trace(this.outline.filter((i) => i % 5 === 0), this.inset, ox, oy);
    ctx.closePath();
    ctx.strokeStyle = colors.asphalt;
    ctx.lineWidth = 3;
    ctx.stroke();
    for (const k of this.camera === "1" ? [0, 1] : [1, 0]) {
      const [x, y] = this.project(this.inset, cars[k].x, cars[k].y, ox, oy);
      ctx.beginPath();
      ctx.arc(x, y, 4, 0, 7);
      ctx.fillStyle = colors.cars[k];
      ctx.fill();
    }
  }
}

/** Formelauto von oben, Nase nach rechts, Maße in Metern mal ``scale``. */
function drawFormulaCar(ctx, scale, color, colors) {
  ctx.scale(scale, scale);
  ctx.fillStyle = colors.ink;
  for (const [x, y] of [[1.55, 0.78], [1.55, -0.78], [-1.75, 0.76], [-1.75, -0.76]]) {
    ctx.beginPath();
    ctx.roundRect(x - 0.36, y - 0.19, 0.72, 0.38, 0.1);
    ctx.fill();
  }
  ctx.beginPath();
  ctx.moveTo(2.6, -0.12);
  ctx.lineTo(1.2, -0.28);
  ctx.lineTo(0.5, -0.72);
  ctx.lineTo(-0.9, -0.68);
  ctx.lineTo(-2.3, -0.24);
  ctx.lineTo(-2.3, 0.24);
  ctx.lineTo(-0.9, 0.68);
  ctx.lineTo(0.5, 0.72);
  ctx.lineTo(1.2, 0.28);
  ctx.lineTo(2.6, 0.12);
  ctx.closePath();
  ctx.fillStyle = color;
  ctx.strokeStyle = colors.panel;
  ctx.lineWidth = 0.12;
  ctx.stroke();
  ctx.fill();
  ctx.fillRect(2.3, -0.95, 0.42, 1.9); // Frontflügel
  ctx.fillRect(-2.75, -0.62, 0.42, 1.24); // Heckflügel
  ctx.beginPath();
  ctx.ellipse(0.15, 0, 0.42, 0.24, 0, 0, 7);
  ctx.fillStyle = colors.panel;
  ctx.fill();
}

/** Drehung, bei der die Strecke die Fläche am besten füllt. Gespiegelt wird nie. */
function bestAngle(track, width, height) {
  let best = { scale: 0, angle: 0 };
  for (let degree = 0; degree < 180; degree += 3) {
    const angle = (degree * Math.PI) / 180;
    const [c, s] = [Math.cos(angle), Math.sin(angle)];
    let [x0, x1, y0, y1] = [Infinity, -Infinity, Infinity, -Infinity];
    for (let i = 0; i < track.x.length; i += 8) {
      const x = track.x[i] * c - track.y[i] * s;
      const y = track.x[i] * s + track.y[i] * c;
      x0 = Math.min(x0, x);
      x1 = Math.max(x1, x);
      y0 = Math.min(y0, y);
      y1 = Math.max(y1, y);
    }
    const scale = Math.min(width / (x1 - x0), height / (y1 - y0));
    if (scale > best.scale * 1.01) best = { scale, angle };
  }
  return best.angle;
}
