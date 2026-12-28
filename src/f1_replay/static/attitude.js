/** Kurvenlage: beide Autos von hinten, mit Neigung und der Last auf jeder Seite. */
import { element, seconds } from "./format.js";

const EXAGGERATION = 10; // so viel stärker neigt sich das gezeichnete Auto
const GRAVITY = 9.81;
const GROUND = 58; // Höhe der Fahrbahn im Bild
// 40 Einheiten sind ein Meter. Räder und Fahrbahn bleiben stehen, nur die Karosserie neigt sich.
const REAR = `
<svg viewBox="0 0 120 78" aria-hidden="true">
  <g class="road">
    <path class="ground" d="M8 ${GROUND + 1.5}h104" />
    <path class="arm" d="M34 47h52M34 40l16 4M86 40l-16 4" />
    <g class="body">
      <path class="hull" d="M37 53l5-9 10-4 4-17q4-3 8 0l4 17 10 4 5 9z" />
      <path class="wing" d="M39 14h42v7H39zM39 12h2.5v24H39zM78.5 12H81v24h-2.5z" />
    </g>
    <rect class="tyre" x="20" y="30" width="16" height="28" rx="4" />
    <rect class="tyre" x="84" y="30" width="16" height="28" rx="4" />
  </g>
</svg>`;

export class Attitude {
  constructor(root) {
    this.cars = [0, 1].map((k) => {
      const drawing = element("div", { className: "rear" });
      drawing.innerHTML = REAR;
      const [left, right, code, angle, side, more] = ["b", "b", "span", "b", "span", "small"].map((tag) => element(tag));
      const load = (name, value) => element("div", { className: "load" }, value, element("span", {}, name));
      root.append(
        element(
          "figure",
          { "data-car": k },
          element("div", { className: "view" }, load("links", left), drawing, load("rechts", right)),
          element("figcaption", {}, element("i", { className: "key" }), code, angle, side, more),
        ),
      );
      return { left, right, code, angle, side, more, road: drawing.querySelector(".road"), body: drawing.querySelector(".body") };
    });
  }

  load(cars) {
    this.cars.forEach((car, k) => {
      car.code.textContent = cars[k].short;
      car.peak = `max. ${seconds(cars[k].peakLean, 1)}°`;
    });
  }

  draw(states) {
    states.forEach(({ loads, lean, bank }, k) => {
      const car = this.cars[k];
      const tonnes = (a, b) => `${seconds((loads[a] + loads[b]) / GRAVITY, 1)} t`;
      car.left.textContent = tonnes(0, 2);
      car.right.textContent = tonnes(1, 3);
      car.road.setAttribute("transform", `rotate(${(-bank).toFixed(2)} 60 ${GROUND})`);
      car.body.setAttribute("transform", `rotate(${(lean * EXAGGERATION).toFixed(2)} 60 46)`);
      const angle = Math.round(Math.abs(lean) * 10) / 10;
      car.angle.textContent = `${seconds(angle, 1)}°`;
      car.side.textContent = angle ? (lean > 0 ? "nach rechts" : "nach links") : "gerade";
      const slope = Math.round(Math.abs(bank));
      car.more.textContent = slope ? `${car.peak} · Überhöhung ${slope}°` : car.peak;
    });
  }
}
