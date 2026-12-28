/** Verlauf der Strecke in Metern: Mitte, Höhe, Querneigung, Fahrlinie und Gelände. */
export const HALF_WIDTH = 6; // angenommen, die Quelle kennt keine Breite

export class Course {
  constructor({ x, y, z, bank, line, step, length, terrain }) {
    Object.assign(this, { x, y, z, line, step, length, terrain });
    this.n = x.length;
    /** Querneigung als Gefälle nach links, 0 auf ebener Strecke */
    this.slope = Float64Array.from({ length: this.n }, (_, i) => (bank ? Math.tan((bank[i] * Math.PI) / 180) : 0));
    // Einheitsvektoren nach links
    this.nx = new Float64Array(this.n);
    this.ny = new Float64Array(this.n);
    for (let i = 0; i < this.n; i++) {
      const [a, b] = [this.wrap(i - 2), this.wrap(i + 2)];
      const [dx, dy] = [x[b] - x[a], y[b] - y[a]];
      const norm = Math.hypot(dx, dy) || 1;
      this.nx[i] = -dy / norm;
      this.ny[i] = dx / norm;
    }
    /** Krümmung der Streckenmitte in 1/m, links positiv */
    this.bend = Float64Array.from({ length: this.n }, (_, i) => {
      const [a, b] = [this.wrap(i - 4), this.wrap(i + 4)];
      return (this.nx[a] * this.ny[b] - this.ny[a] * this.nx[b]) / (8 * step);
    });
  }

  wrap(i) {
    return ((i % this.n) + this.n) % this.n;
  }

  /** Wert einer Reihe ``row`` an der Stelle ``s`` in Metern. */
  at(row, s) {
    const f = s / this.step;
    const i = Math.floor(f);
    const [a, b] = [row[this.wrap(i)], row[this.wrap(i + 1)]];
    return a + (b - a) * (f - i);
  }

  /** Wie viel ein Punkt ``offset`` Meter links der Mitte höher liegt als sie. Der Rand setzt sich eben fort. */
  rise(slope, offset) {
    return -slope * Math.min(Math.max(offset, -HALF_WIDTH), HALF_WIDTH);
  }

  height(s, offset) {
    return this.at(this.z, s) + this.rise(this.at(this.slope, s), offset);
  }

  /** Meter, die ein Ort links der Mitte liegt. */
  across(s, x, y) {
    return (x - this.at(this.x, s)) * this.at(this.nx, s) + (y - this.at(this.y, s)) * this.at(this.ny, s);
  }

  /** Punkt ``offset`` Meter links der Mitte. */
  beside(s, offset) {
    return {
      x: this.at(this.x, s) + this.at(this.nx, s) * offset,
      y: this.at(this.y, s) + this.at(this.ny, s) * offset,
      z: this.height(s, offset),
    };
  }

  /** Kürzester Weg entlang der Runde von ``a`` nach ``b``, vorwärts positiv. */
  between(a, b) {
    const d = (b - a) % this.length;
    return d > this.length / 2 ? d - this.length : d < -this.length / 2 ? d + this.length : d;
  }

  distanceTo(x, y) {
    let best = Infinity;
    for (let i = 0; i < this.n; i += 2) best = Math.min(best, (this.x[i] - x) ** 2 + (this.y[i] - y) ** 2);
    return Math.sqrt(best);
  }

  /** Geländehöhe, auf denselben Dreiecken wie gezeichnet. */
  ground(x, y) {
    const { x: west, y: south, cell, cols, rows, heights } = this.terrain;
    const u = Math.min(Math.max((x - west) / cell, 0), cols - 1.001);
    const v = Math.min(Math.max((y - south) / cell, 0), rows - 1.001);
    const [i, j] = [Math.floor(u), Math.floor(v)];
    const [p, q] = [u - i, v - j];
    const h = (c, r) => heights[(j + r) * cols + i + c];
    if (p + q <= 1) return h(0, 0) + p * (h(1, 0) - h(0, 0)) + q * (h(0, 1) - h(0, 0));
    return h(1, 1) + (1 - p) * (h(0, 1) - h(1, 1)) + (1 - q) * (h(1, 0) - h(1, 1));
  }

  /** Liegt die Strecke hier auf einer Brücke, etwa an der Kreuzung in Suzuka? */
  isBridge(i) {
    const low = this.z[i] - Math.abs(this.slope[i]) * HALF_WIDTH;
    return low - this.ground(this.x[i], this.y[i]) > 2.5;
  }

  /**
   * Randsteine: dort, wo die geschätzte Fahrlinie in einer Kurve den Rand berührt.
   * Liefert Abschnitte { side, from, to } in Punkten, links ist side = 1.
   */
  kerbs() {
    const reach = Math.round(40 / this.step);
    const corner = (i) => {
      for (let d = -reach; d <= reach; d += 2) if (Math.abs(this.bend[this.wrap(i + d)]) > 1 / 160) return true;
      return false;
    };
    const found = [];
    for (const side of [1, -1]) {
      const touches = (i) => this.line[this.wrap(i)] * side > 3.7 && corner(i);
      let start = 0;
      while (start < this.n && touches(start)) start++; // nicht mitten in einem Randstein beginnen
      for (let i = start; i < start + this.n; i++) {
        if (!touches(i)) continue;
        const from = i;
        while (i < start + this.n && touches(i)) i++;
        if (i - from >= 4) found.push({ side, from: from - 3, to: i + 3 });
      }
    }
    return found;
  }
}
