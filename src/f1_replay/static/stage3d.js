/** Bühne mit beiden Autos nebeneinander auf rollendem Asphalt. */
import * as THREE from "three";
import { AXLE, CarModel, WHEEL_RADIUS } from "./carmodel.js";
import { element, seconds } from "./format.js";
import { onThemeChange, readColors } from "./theme.js";
import { OrbitControls } from "./vendor/three/OrbitControls.js";
import { RoomEnvironment } from "./vendor/three/RoomEnvironment.js";

const GRAVITY = 9.81;
const LANE = 2; // Abstand jedes Autos von der Mitte
const STRIP = { length: 36, width: 3.5 };
const TILE = 9; // Meter, nach denen sich das Asphaltmuster wiederholt
const PRESS_SCALE = 0.045; // Meter Pfeil je kN Abtrieb
const WHEELS = [[AXLE, -0.84], [AXLE, 0.84], [-AXLE, -0.79], [-AXLE, 0.79]];

export class Stage3D {
  constructor(root) {
    this.root = root;
    this.exaggeration = 10;
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    this.renderer.shadowMap.enabled = true;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.canvas = this.renderer.domElement;
    this.canvas.tabIndex = -1;
    this.canvas.setAttribute("role", "img");
    this.canvas.setAttribute("aria-label", "Simulierte 3D-Ansicht beider Autos");
    root.append(this.canvas);

    this.scene = new THREE.Scene();
    const generator = new THREE.PMREMGenerator(this.renderer);
    this.scene.environment = generator.fromScene(new RoomEnvironment(), 0.04).texture;
    this.scene.environmentIntensity = 0.55;
    generator.dispose();
    const sun = new THREE.DirectionalLight("#ffffff", 2.4);
    sun.position.set(3, 8, 4);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    Object.assign(sun.shadow.camera, { left: -5, right: 5, top: 5, bottom: -5, near: 1, far: 16 });
    sun.shadow.normalBias = 0.02;
    this.scene.add(sun);

    this.camera = new THREE.PerspectiveCamera(32, 1, 0.1, 80);
    this.controls = new OrbitControls(this.camera, this.canvas);
    Object.assign(this.controls, { enablePan: false, minDistance: 5, maxDistance: 22, maxPolarAngle: 1.52 });
    this.canvas.style.touchAction = "pan-y"; // senkrecht wischen scrollt weiter die Seite
    this.controls.addEventListener("start", () => (this.turned = true));
    this.controls.addEventListener("change", () => this.render());

    this.lanes = [0, 1].map((k) => this.buildLane(k));
    this.labels = [0, 1].map((k) => element("div", { className: "car-label", "data-car": k }));
    this.infos = [0, 1].map((k) => buildInfo(k));
    root.append(...this.labels, ...this.infos.map((info) => info.table));
    onThemeChange(() => {
      this.paint();
      this.render();
    });
    new ResizeObserver(() => this.resize()).observe(root);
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
    return { group, asphalt, patches, push, press, car: null };
  }

  load(cars, vehicle, scenes) {
    this.cars = cars;
    this.vehicle = vehicle;
    this.last = null;
    const highest = (values) => values.reduce((a, b) => Math.max(a, b), 0);
    const all = scenes.filter(Boolean).flatMap((scene) => scene.cars);
    this.strongest = highest(all.map((car) => highest(car.downforce)));
    // Größte Einfederung der Runde. Verstärkt gezeichnet, startet die Karosserie um so
    // viel höher, dass sie genau dort wieder auf ihre echte Höhe kommt.
    this.deepest = highest(all.flatMap((car) => car.loads.map((row, i) => this.travel(highest(row), i))));
    this.lanes.forEach((lane, k) => {
      if (lane.car) {
        lane.group.remove(lane.car.group);
        lane.car.dispose();
      }
      this.labels[k].textContent = this.infos[k].name.textContent = cars[k].code;
      lane.car = new CarModel(readColors().cars[k], cars[k].compound);
      lane.group.add(lane.car.group);
    });
    this.paint();
    this.resize();
  }

  /** Federweg in Metern gegenüber dem stehenden Auto. */
  travel(load, wheel) {
    return (load - this.vehicle.restLoads[wheel]) / this.vehicle.stiffness / 1000;
  }

  paint() {
    const colors = readColors();
    this.lanes.forEach((lane, k) => {
      lane.asphalt.map?.dispose();
      lane.asphalt.map = asphaltTexture(colors);
      lane.asphalt.needsUpdate = true;
      lane.car?.materials.paint.color.set(colors.cars[k]);
      lane.push.material.color.set(colors.cars[k]);
      lane.patches.forEach((patch) => patch.material.color.set(colors.cars[k]));
      lane.press.children.forEach((part) => part.material.color.set(colors["ink-2"]));
    });
  }

  setExaggeration(factor) {
    this.exaggeration = factor;
    if (this.last) this.draw(...this.last);
  }

  resize() {
    const { clientWidth: width, clientHeight: height } = this.root;
    if (!width || !height) return;
    this.renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
    this.renderer.setSize(width, height);
    this.camera.aspect = width / height;
    if (!this.turned) {
      // Von schräg hinten, damit links im Bild auch links am Auto ist. So weit weg,
      // dass beide Autos auch im Hochformat ins Bild passen.
      const distance = 11.5 * Math.max(1, 1.4 / this.camera.aspect);
      this.controls.target.set(0, 1.05, 0);
      this.camera.position.set(-0.8, 0.36, 0.5).normalize().multiplyScalar(distance).add(this.controls.target);
    }
    this.camera.updateProjectionMatrix();
    this.controls.update();
    this.render();
  }

  /** ``pace``: Abspieltempo. Schneller als 1× soll die Straße nicht flimmern. */
  draw(scene, t, pace = 1) {
    this.last = [scene, t, pace];
    if (!this.cars) return;
    this.lanes.forEach((lane, k) => this.drawCar(lane, scene.car(k, t), k, Math.min(1 / pace, 1)));
    this.render();
  }

  drawCar(lane, state, k, slow) {
    const { exaggeration } = this;
    const travel = state.loads.map((load, i) => this.travel(load, i));
    const speed = state.speed / 3.6;
    // Lenkwinkel, den ein Auto für diesen Kurvenradius mindestens braucht
    const curvature = speed > 5 ? (state.gLat * GRAVITY) / speed ** 2 : 0;
    lane.car.setPose({
      travel: travel.map((v) => v * exaggeration),
      lift: this.deepest * (exaggeration - 1),
      steer: Math.atan(2 * AXLE * curvature),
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
    lane.push.geometry = flatArrow(edge, 0.3 + size * 0.36);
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
    this.anchors ??= [];
    this.anchors[k] = new THREE.Vector3(-0.15, top + this.strongest * PRESS_SCALE + 0.05, lane.group.position.z);
  }

  render() {
    this.renderer.render(this.scene, this.camera);
    this.anchors?.forEach((anchor, k) => {
      const at = anchor.clone().project(this.camera);
      const label = this.labels[k];
      const [w, h] = [label.offsetWidth, label.offsetHeight];
      const x = ((at.x + 1) / 2) * this.root.clientWidth - w / 2;
      const y = ((1 - at.y) / 2) * this.root.clientHeight - h;
      const inside = (v, size) => Math.min(Math.max(v, 0), Math.max(size, 0));
      label.style.transform = `translate(${inside(x, this.root.clientWidth - w)}px, ${inside(y, this.root.clientHeight - h)}px)`;
    });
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

function canvasTexture(width, height, paint) {
  const canvas = element("canvas", { width, height });
  paint(canvas.getContext("2d"));
  const texture = new THREE.CanvasTexture(canvas);
  texture.anisotropy = 8;
  return texture;
}

/** Asphalt mit Körnung, Fugen und Randlinien. Die Fugen machen das Tempo sichtbar. */
function asphaltTexture(colors) {
  const [w, h] = [1024, 400];
  const texture = canvasTexture(w, h, (ctx) => {
    ctx.fillStyle = colors.asphalt;
    ctx.fillRect(0, 0, w, h);
    let seed = 7;
    const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    for (let i = 0; i < 16000; i++) {
      ctx.fillStyle = random() > 0.5 ? "rgb(255 255 255 / .07)" : "rgb(0 0 0 / .09)";
      ctx.fillRect(random() * w, random() * h, 2, 2);
    }
    ctx.fillStyle = "rgb(0 0 0 / .16)";
    ctx.fillRect(0, 0, 6, h);
    ctx.fillRect(w / 2, 0, 6, h);
    ctx.fillStyle = "rgb(255 255 255 / .75)";
    ctx.fillRect(0, 10, w / 2, 11);
    ctx.fillRect(0, h - 21, w / 2, 11);
  });
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.wrapS = THREE.RepeatWrapping;
  texture.repeat.x = STRIP.length / TILE;
  return texture;
}

/** Blendet das Asphaltband vorn und hinten aus. */
function fadeTexture() {
  return canvasTexture(256, 4, (ctx) => {
    const gradient = ctx.createLinearGradient(0, 0, 256, 0);
    [[0, "#000"], [0.28, "#fff"], [0.72, "#fff"], [1, "#000"]].forEach(([at, color]) => gradient.addColorStop(at, color));
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, 256, 4);
  });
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
