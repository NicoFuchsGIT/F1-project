/** Eine Szene (Ghost oder Rennen) an beliebigen Zeitpunkten auslesen. */
export class Scene {
  constructor(data) {
    this.start = data.start; // negativ, wenn die Szene schon vor der Ziellinie beginnt
    this.duration = data.duration;
    this.step = data.step;
    this.gap = data.gap;
    this.cars = data.cars.map((car) => ({ ...car, heading: headings(car.x, car.y) }));
    this.last = this.gap.length - 1;
  }

  /** Bildindex und Anteil bis zum nächsten Bild; das letzte Bild ist meist kürzer. */
  frame(t) {
    const i = Math.min(Math.floor((t - this.start) / this.step + 1e-9), this.last - 1);
    const begin = this.start + i * this.step;
    const end = i === this.last - 1 ? this.duration : begin + this.step;
    return [i, Math.min(Math.max((t - begin) / (end - begin), 0), 1)];
  }

  car(k, t) {
    const [i, u] = this.frame(t);
    const car = this.cars[k];
    const mix = (row) => row[i] + (row[i + 1] - row[i]) * u;
    const turn = Math.atan2(
      Math.sin(car.heading[i + 1] - car.heading[i]),
      Math.cos(car.heading[i + 1] - car.heading[i]),
    );
    return {
      x: mix(car.x),
      y: mix(car.y),
      heading: car.heading[i] + turn * u,
      progress: mix(car.progress),
      speed: mix(car.speed),
      throttle: mix(car.throttle),
      brake: car.brake[i],
      gear: car.gear[i],
      gLong: mix(car.gLong),
      gLat: mix(car.gLat),
      drs: car.drs ? car.drs[i] : null,
      downforce: mix(car.downforce),
      loads: car.loads.map(mix),
      lean: mix(car.lean),
      bank: car.bank ? mix(car.bank) : 0,
    };
  }

  gapAt(t) {
    const [i, u] = this.frame(t);
    return this.gap[i] + (this.gap[i + 1] - this.gap[i]) * u;
  }

  /** Wann ist Auto k an dieser Stelle seiner Runde? */
  timeAt(k, progress) {
    const row = this.cars[k].progress;
    let low = 0;
    let high = this.last;
    if (progress <= row[0]) return this.start;
    while (high - low > 1) {
      const mid = (low + high) >> 1;
      if (row[mid] < progress) low = mid;
      else high = mid;
    }
    const u = Math.min((progress - row[low]) / (row[high] - row[low] || 1), 1);
    return Math.min(this.start + (low + u) * this.step, this.duration);
  }

  /** Alle Führungswechsel: Zeitpunkt und welches Auto danach vorn liegt. */
  leadChanges() {
    const changes = [];
    for (let i = 1; i <= this.last; i++) {
      if (this.gap[i - 1] > 0 === this.gap[i] > 0) continue;
      changes.push({ t: this.start + i * this.step, leader: this.gap[i] > 0 ? 0 : 1 });
    }
    return changes;
  }
}

/** Fahrtrichtung je Bild. Steht das Auto, bleibt die letzte Richtung erhalten. */
function headings(x, y) {
  const n = x.length;
  const out = new Float64Array(n).fill(NaN);
  for (let i = 0; i < n; i++) {
    const a = Math.max(i - 1, 0);
    const b = Math.min(i + 1, n - 1);
    const dx = x[b] - x[a];
    const dy = y[b] - y[a];
    if (Math.hypot(dx, dy) > 0.4) out[i] = Math.atan2(dy, dx);
    else if (i > 0) out[i] = out[i - 1];
  }
  const first = out.findIndex((h) => !Number.isNaN(h));
  return out.fill(first < 0 ? 0 : out[first], 0, first < 0 ? n : first);
}
