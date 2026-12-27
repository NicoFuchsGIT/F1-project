import { element, km, metres, seconds } from "./format.js";

const NS = "http://www.w3.org/2000/svg";
const LEFT = 38;
const RIGHT = 8;
const HEAD = 30; // Platz für den Namen über jedem Diagramm
const NAME = 20; // Grundlinie des Namens in diesem Platz
const AXIS = 18;
const ROWS = [
  { id: "gain", name: "Zeitgewinn", share: 0.27 },
  { id: "speed", name: "Speed in km/h", share: 0.39 },
  { id: "throttle", name: "Gas in %", share: 0.2 },
  { id: "brake", name: "Bremse", share: 0.14 },
];

const svg = (tag, props = {}, text) => {
  const node = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(props)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  return node;
};

export class Charts {
  constructor(root, onSeek) {
    this.root = root;
    this.svg = svg("svg", { role: "img", "aria-label": "Telemetrie über die Runde" });
    this.tooltip = element("div", { className: "tooltip", hidden: true });
    root.append(this.svg, this.tooltip);
    new ResizeObserver(() => this.render()).observe(root);
    this.svg.addEventListener("pointermove", (event) => this.hover(event));
    this.svg.addEventListener("pointerleave", () => this.leave());
    this.svg.addEventListener("click", (event) => {
      if (this.data) onSeek(this.distanceAt(event));
    });
  }

  load(data, track, cars) {
    this.data = data;
    this.track = track;
    this.codes = cars.map((car) => car.code);
    this.shorts = cars.map((car) => car.short);
    this.length = data.distance.at(-1);
    this.leave();
    this.render();
  }

  render() {
    const { data } = this;
    this.width = this.root.clientWidth;
    this.height = this.root.clientHeight;
    if (!data || !this.width) return;
    this.svg.replaceChildren();
    this.x = (d) => LEFT + (d / this.length) * (this.width - LEFT - RIGHT);
    const room = this.height - AXIS - HEAD * ROWS.length;
    let top = 0;
    for (const { id, name, share } of ROWS) {
      const y0 = top + HEAD;
      const y1 = y0 + room * share;
      this.svg.append(svg("text", { class: "name", x: 0, y: top + NAME }, name));
      this[id](y0, y1);
      top = y1;
    }
    this.bottom = top;
    this.axis();
    this.hair = svg("line", { class: "hair", y1: HEAD, y2: this.bottom, visibility: "hidden" });
    this.heads = [1, 0].map((k) => svg("line", { class: `head s${k}`, y1: HEAD, y2: this.bottom })).reverse();
    this.svg.append(this.hair, this.heads[1], this.heads[0]);
    if (this.progress) this.setProgress(this.progress);
  }

  grid(y, label) {
    this.svg.append(
      svg("line", { class: "grid", x1: LEFT, x2: this.width - RIGHT, y1: y, y2: y }),
      svg("text", { x: LEFT - 6, y: y + 4, "text-anchor": "end" }, label),
    );
  }

  path(row, y) {
    return row.map((v, i) => `${i ? "L" : "M"}${this.x(this.data.distance[i]).toFixed(1)} ${y(v).toFixed(1)}`).join("");
  }

  line(row, y, className) {
    this.svg.append(svg("path", { class: `curve ${className}`, d: this.path(row, y) }));
  }

  gain(y0, y1) {
    const row = this.data.gain;
    const high = Math.max(...row, 0);
    const low = Math.min(...row, 0);
    const range = Math.max(high - low, 0.1);
    const step = niceStep(range / 3);
    // Ein winziger Ausschlag auf die andere Seite bekommt keine eigene Achsenstufe.
    const steps = (v) => (v < range * 0.05 ? 0 : Math.ceil(v / step - 1e-9) * step);
    const [max, min] = [steps(high), -steps(-low)];
    const y = (v) => y1 - ((v - min) / (max - min || step)) * (y1 - y0);
    const decimals = step < 0.1 ? 2 : step < 1 ? 1 : 0;
    for (let v = min; v <= max + step / 2; v += step) {
      this.grid(y(v), seconds(Math.abs(v) < step / 2 ? 0 : Math.abs(v), decimals));
    }
    // Fläche über null in der Farbe von A, darunter in der von B.
    [(v) => Math.max(v, 0), (v) => Math.min(v, 0)].forEach((clip, k) => {
      const edge = this.path(row.map(clip), y);
      this.svg.append(
        svg("path", { class: `wash f${k}`, d: `${edge}L${this.x(this.length)} ${y(0)}L${LEFT} ${y(0)}Z` }),
      );
    });
    this.line(row, y, "diff");
    const hint = `seit Rundenbeginn in s, oben ${this.codes[0]}, unten ${this.codes[1]}`;
    this.svg.append(svg("text", { x: 74, y: y0 - HEAD + NAME }, hint));
  }

  speed(y0, y1) {
    const all = this.data.speed.flat();
    const max = Math.ceil(Math.max(...all) / 50) * 50;
    const y = (v) => y1 - (v / max) * (y1 - y0);
    for (let v = 0; v <= max; v += 100) this.grid(y(v), v);
    for (const k of [1, 0]) this.line(this.data.speed[k], y, `s${k}`);
  }

  throttle(y0, y1) {
    const y = (v) => y1 - (v / 100) * (y1 - y0);
    for (const v of [0, 100]) this.grid(y(v), v);
    for (const k of [1, 0]) this.line(this.data.throttle[k], y, `s${k}`);
  }

  /** Die Bremse kennt nur an oder aus, deshalb Balken statt Kurve. */
  brake(y0, y1) {
    const height = Math.min((y1 - y0 - 6) / 2, 12);
    this.data.brake.forEach((row, k) => {
      const y = y0 + k * (height + 4);
      this.svg.append(svg("text", { x: LEFT - 6, y: y + height / 2 + 4, "text-anchor": "end" }, this.shorts[k]));
      this.svg.append(
        svg("line", { class: "grid", x1: LEFT, x2: this.width - RIGHT, y1: y + height / 2, y2: y + height / 2 }),
      );
      for (let i = 0; i < row.length; i++) {
        if (!row[i]) continue;
        const from = i;
        while (row[i + 1]) i++;
        const x = this.x(this.data.distance[from]);
        const end = this.x(this.data.distance[Math.min(i + 1, row.length - 1)]);
        this.svg.append(svg("rect", { class: `f${k}`, x, y, width: Math.max(end - x, 1.5), height, rx: 2 }));
      }
    });
  }

  axis() {
    const step = this.length > 4500 ? 1000 : 500;
    for (let d = 0; d <= this.length; d += step) {
      const anchor = d ? "middle" : "start";
      this.svg.append(svg("text", { x: this.x(d), y: this.bottom + 14, "text-anchor": anchor }, km(d)));
    }
  }

  setProgress(progress) {
    this.progress = progress;
    progress.forEach((p, k) => {
      const inside = p >= 0 && p <= this.length;
      const x = this.x(Math.min(Math.max(p, 0), this.length)).toFixed(1);
      this.heads[k].setAttribute("transform", `translate(${x} 0)`);
      this.heads[k].setAttribute("visibility", inside ? "visible" : "hidden");
    });
  }

  distanceAt(event) {
    const x = event.clientX - this.svg.getBoundingClientRect().left;
    const share = (x - LEFT) / (this.width - LEFT - RIGHT);
    return Math.min(Math.max(share, 0), 1) * this.length;
  }

  hover(event) {
    const { data } = this;
    if (!data) return;
    const i = Math.round((this.distanceAt(event) / this.length) * (data.distance.length - 1));
    const x = this.x(data.distance[i]);
    this.hair.setAttribute("transform", `translate(${x} 0)`);
    this.hair.setAttribute("visibility", "visible");
    const row = (tag, ...cells) => element("tr", {}, ...cells.map((c) => element(tag, {}, c)));
    const heads = this.codes.map((code, k) => {
      const key = element("i", { className: "key" });
      key.style.setProperty("--car", `var(--${k ? "b" : "a"})`);
      return element("th", {}, key, code);
    });
    const gain = data.gain[i];
    this.tooltip.replaceChildren(
      element(
        "table",
        {},
        element("tr", {}, element("th", {}, metres(data.distance[i])), ...heads),
        row("td", "km/h", ...data.speed.map((r) => `${r[i]}`)),
        row("td", "Gas", ...data.throttle.map((r) => `${r[i]} %`)),
        row("td", "Bremse", ...data.brake.map((r) => (r[i] ? "an" : "aus"))),
      ),
      element("div", {}, gain === 0 ? "kein Zeitgewinn" : `${this.codes[gain > 0 ? 0 : 1]} ${seconds(Math.abs(gain))} s gewonnen`),
    );
    this.tooltip.hidden = false;
    const width = this.tooltip.offsetWidth;
    this.tooltip.style.left = `${x + 14 + width > this.width ? x - 14 - width : x + 14}px`;
    this.tooltip.style.top = `${Math.min(Math.max(event.offsetY - 40, 0), this.height - this.tooltip.offsetHeight)}px`;
  }

  leave() {
    this.tooltip.hidden = true;
    this.hair?.setAttribute("visibility", "hidden");
  }
}

function niceStep(raw) {
  const power = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 5, 10].map((m) => m * power).find((step) => step >= raw);
}
