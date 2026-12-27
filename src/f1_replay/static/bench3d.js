/** Vergleich: beide Autos nebeneinander auf rollendem Asphalt, mit Kräften. */
import * as THREE from "three";
import { AXLE, WHEEL_RADIUS } from "./carmodel.js";
import { element, seconds } from "./format.js";
import { Stage } from "./stage.js";
import { canvasTexture, grain } from "./textures.js";
import { OrbitControls } from "./vendor/three/OrbitControls.js";

const GRAVITY = 9.81;
const LANE = 2.3; // Abstand jedes Autos von der Mitte
const STRIP = { length: 36, width: 4 };
const TILE = 9; // Meter, nach denen sich das Asphaltmuster wiederholt
const PRESS_SCALE = 0.045; // Meter Pfeil je kN Abtrieb
const WHEELS = [[AXLE, -0.84], [AXLE, 0.84], [-AXLE, -0.79], [-AXLE, 0.79]];

export class Bench extends Stage {
  constructor(root) {
    super(root, "Simulierter Vergleich beider Autos in 3D");
    this.exaggeration = 10;
    this.sun.position.set(3, 8, 4);
    this.setShadowRange(5, 8);
    this.sun.shadow.normalBias = 0.02;
    this.controls = new OrbitControls(this.camera, this.canvas);
    Object.assign(this.controls, { enablePan: false, minDistance: 5, maxDistance: 22, maxPolarAngle: 1.52 });
    this.canvas.style.touchAction = "pan-y"; // senkrecht wischen scrollt weiter die Seite
    this.controls.addEventListener("start", () => (this.turned = true));
    this.controls.addEventListener("change", () => this.render());

    this.lanes = [0, 1].map((k) => this.buildLane(k));
    this.infos = [0, 1].map((k) => buildInfo(k));
    root.append(...this.infos.map((info) => info.table));
  }

  buildLane(k) {
    const group = new THREE.Group();
    group.position.z = k ? LANE : -LANE; // Auto A links, wie auf der Karte
    this.scene.add(group);
    const asphalt = new THREE.MeshStandardMaterial({ roughness: 1, transparent: true });
    asphalt.alphaMap = fadeTexture();
    const strip = new THREE.Mesh(new THREE.PlaneGeometry(STRIP.length, STRIP.width), asphalt);
    strip.rotation.x = -Math.PI / 2;
    strip.receiveShadow = true;
    group.add(strip);

    const flat = () => new THREE.MeshBasicMaterial({ transparent: true, opacity: 0.85, depthWrite: false });
    const patches = WHEELS.map(([x, z]) => {
      const patch = new THREE.Mesh(new THREE.RingGeometry(0.86, 1, 48), flat());
      patch.rotation.x = -Math.PI / 2;
      patch.position.set(x, 0.012, z);
      group.add(patch);
      return patch;
    });
    const push = new THREE.Mesh(new THREE.BufferGeometry(), flat());
    push.position.y = 0.016;
    group.add(push);
    const press = arrow();
    group.add(press);
    return { group, asphalt, patches, push, press };
  }

  build() {
    const highest = (values) => values.reduce((a, b) => Math.max(a, b), 0);
    const all = this.scenes.flatMap((scene) => scene.cars);
    this.strongest = highest(all.map((car) => highest(car.downforce)));
    // Größte Einfederung der Runde. Verstärkt gezeichnet, startet die Karosserie um so
    // viel höher, dass sie genau dort wieder auf ihre echte Höhe kommt.
    this.deepest = highest(all.flatMap((car) => car.loads.map((row, i) => this.travel(highest(row), i))));
    this.lanes.forEach((lane, k) => {
      this.infos[k].name.textContent = this.replay.cars[k].code;
      lane.group.add(this.models[k].group);
    });
  }

  paint(colors) {
    super.paint(colors);
    this.lanes.forEach((lane, k) => {
      lane.asphalt.map?.dispose();
      lane.asphalt.map = asphaltTexture(colors);
      lane.asphalt.needsUpdate = true;
      lane.push.material.color.set(colors.cars[k]);
      lane.patches.forEach((patch) => patch.material.color.set(colors.cars[k]));
      lane.press.children.forEach((part) => part.material.color.set(colors["ink-2"]));
    });
  }

  setExaggeration(factor) {
    this.exaggeration = factor;
    if (this.last) this.draw(...this.last);
  }

  /** Ausgangsblick, solange niemand die Ansicht gedreht hat. */
  frame() {
    if (!this.turned) {
      // Von schräg hinten, damit links im Bild auch links am Auto ist. So weit weg,
      // dass beide Autos auch im Hochformat ins Bild passen.
      const distance = 12 * Math.max(1, 1.4 / this.camera.aspect);
      this.controls.target.set(0, 1.05, 0);
      this.camera.position.set(-0.8, 0.36, 0.5).normalize().multiplyScalar(distance).add(this.controls.target);
    }
    this.controls.update();
  }

  /** ``pace``: Abspieltempo. Schneller als 1× soll die Straße nicht flimmern. */
  draw(scene, t, pace = 1) {
    this.last = [scene, t, pace];
    this.lanes.forEach((lane, k) => this.drawCar(lane, scene.car(k, t), k, Math.min(1 / pace, 1)));
    this.render();
  }

  drawCar(lane, state, k, slow) {
    const { exaggeration } = this;
    const travel = state.loads.map((load, i) => this.travel(load, i));
    this.models[k].setPose({
      travel: travel.map((v) => v * exaggeration),
      lift: this.deepest * (exaggeration - 1),
      steer: this.steering(state),
      // Langsamer als in echt, sonst scheint sich das Rad rückwärts zu drehen.
      roll: (state.progress / WHEEL_RADIUS) * 0.07 * slow,
      drs: state.drs === 1,
    });
    lane.asphalt.map.offset.x = ((state.progress * slow) / TILE) % 1;

    // Kreisfläche unter jedem Rad wächst mit der Last.
    lane.patches.forEach((patch, i) => patch.scale.setScalar(0.2 + 0.16 * Math.sqrt(state.loads[i])));
    const size = Math.hypot(state.gLong, state.gLat);
    lane.push.visible = size > 0.3;
    lane.push.geometry.dispose();
    // Der Pfeil beginnt am Rand des Autos, sonst läge er darunter.
    const direction = Math.atan2(state.gLat, state.gLong);
    const edge = 1 / Math.hypot(Math.cos(direction) / 3, Math.sin(direction) / 1.1);
    lane.push.geometry = flatArrow(edge, 0.3 + size * 0.27);
    lane.push.rotation.y = direction;
    const length = state.downforce * PRESS_SCALE;
    lane.press.visible = length > 0.06;
    const top = 1.1 + this.deepest * exaggeration;
    setArrow(lane.press, length, top);

    const tonnes = seconds(state.downforce / GRAVITY, 1);
    const millimetres = (a, b) => `${Math.round(((travel[a] + travel[b]) / 2) * 1000)} mm`;
    const { press, front, rear, drs } = this.infos[k];
    press.textContent = `≈ ${tonnes} t`;
    front.textContent = millimetres(0, 1);
    rear.textContent = millimetres(2, 3);
    drs.parentElement.hidden = state.drs === null;
    drs.textContent = state.drs ? "offen" : "zu";
    this.anchors[k] = new THREE.Vector3(-0.15, top + this.strongest * PRESS_SCALE + 0.05, lane.group.position.z);
  }
}

/** Werte eines Autos in der Ecke der Bühne: Name und je Zeile ein Feld. */
function buildInfo(k) {
  const name = element("span");
  const fields = { press: element("td"), front: element("td"), rear: element("td"), drs: element("td") };
  const names = { press: "Abtrieb", front: "Federweg vorn", rear: "Federweg hinten", drs: "DRS" };
  const table = element(
    "table",
    { className: "car-info", "data-car": k },
    element("caption", {}, element("i", { className: "key" }), name),
    ...Object.keys(fields).map((key) => element("tr", {}, element("th", { scope: "row" }, names[key]), fields[key])),
  );
  return { table, name, ...fields };
}

/** Asphalt mit Körnung, Fugen und Randlinien. Die Fugen machen das Tempo sichtbar. */
function asphaltTexture(colors) {
  const [w, h] = [1024, 400];
  const texture = canvasTexture(w, h, (ctx) => {
    ctx.fillStyle = colors.asphalt;
    ctx.fillRect(0, 0, w, h);
    grain(ctx, w, h, 16000);
    ctx.fillStyle = "rgb(0 0 0 / .16)";
    ctx.fillRect(0, 0, 6, h);
    ctx.fillRect(w / 2, 0, 6, h);
    ctx.fillStyle = "rgb(255 255 255 / .75)";
    ctx.fillRect(0, 10, w / 2, 11);
    ctx.fillRect(0, h - 21, w / 2, 11);
  });
  texture.repeat.x = STRIP.length / TILE;
  return texture;
}

/** Blendet das Asphaltband vorn und hinten aus. */
function fadeTexture() {
  const texture = canvasTexture(256, 4, (ctx) => {
    const gradient = ctx.createLinearGradient(0, 0, 256, 0);
    [[0, "#000"], [0.28, "#fff"], [0.72, "#fff"], [1, "#000"]].forEach(([at, color]) => gradient.addColorStop(at, color));
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, 256, 4);
  });
  texture.colorSpace = THREE.NoColorSpace; // Deckkraft, keine Farbe
  return texture;
}

/** Pfeil auf dem Boden entlang +x, beginnt ``start`` Meter vor der Automitte. */
function flatArrow(start, length) {
  const shape = new THREE.Shape();
  const head = Math.min(0.42, length * 0.5);
  [[0, 0.09], [length - head, 0.09], [length - head, 0.24], [length, 0], [length - head, -0.24], [length - head, -0.09], [0, -0.09]]
    .forEach(([x, y], i) => (i ? shape.lineTo(start + x, y) : shape.moveTo(start + x, y)));
  return new THREE.ShapeGeometry(shape).rotateX(-Math.PI / 2);
}

/** Stehender Pfeil nach unten für den Abtrieb. */
function arrow() {
  const group = new THREE.Group();
  const material = () => new THREE.MeshStandardMaterial({ roughness: 0.6 });
  group.add(new THREE.Mesh(new THREE.CylinderGeometry(0.035, 0.035, 1, 20), material()));
  group.add(new THREE.Mesh(new THREE.ConeGeometry(0.1, 0.2, 24).rotateX(Math.PI), material()));
  return group;
}

function setArrow(group, length, bottom) {
  const [shaft, head] = group.children;
  const tip = Math.min(length, 0.2);
  head.scale.setScalar(tip / 0.2);
  head.position.set(-0.15, bottom + tip / 2, 0);
  shaft.scale.y = Math.max(length - tip, 0.001);
  shaft.position.set(-0.15, bottom + tip + (length - tip) / 2, 0);
}
