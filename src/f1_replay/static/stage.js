/** Gemeinsamer Kern der 3D-Ansichten: Zeichenfläche, Licht, Autos und Namensschilder. */
import * as THREE from "three";
import { AXLE, CarModel } from "./carmodel.js";
import { element } from "./format.js";
import { onThemeChange, readColors } from "./theme.js";
import { RoomEnvironment } from "./vendor/three/RoomEnvironment.js";

const GRAVITY = 9.81;

export class Stage {
  constructor(root, label) {
    this.root = root;
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    this.renderer.shadowMap.enabled = true;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.canvas = this.renderer.domElement;
    this.canvas.tabIndex = -1;
    this.canvas.setAttribute("role", "img");
    this.canvas.setAttribute("aria-label", label);
    root.append(this.canvas);

    this.scene = new THREE.Scene();
    const generator = new THREE.PMREMGenerator(this.renderer);
    this.scene.environment = generator.fromScene(new RoomEnvironment(), 0.04).texture;
    this.scene.environmentIntensity = 0.55;
    generator.dispose();
    this.sun = new THREE.DirectionalLight("#ffffff", 2.4);
    this.sun.castShadow = true;
    this.sun.shadow.mapSize.set(2048, 2048);
    this.scene.add(this.sun, this.sun.target);
    this.camera = new THREE.PerspectiveCamera(32, 1, 0.1, 80);

    this.models = [];
    this.anchors = [];
    this.labels = [0, 1].map((k) => element("div", { className: "car-label", "data-car": k }));
    root.append(...this.labels);
    onThemeChange(() => {
      if (!this.models.length) return;
      this.paint(readColors());
      this.render();
    });
    new ResizeObserver(() => this.resize()).observe(root);
  }

  /** Halber Kasten in Metern, in dem Schatten fallen, und Abstand der Sonne. */
  setShadowRange(half, distance) {
    const range = { left: -half, right: half, top: half, bottom: -half, near: 1, far: distance * 2 };
    Object.assign(this.sun.shadow.camera, range);
  }

  load(replay, scenes) {
    this.last = null;
    this.replay = replay;
    this.scenes = scenes;
    this.models.forEach((model) => {
      model.group.removeFromParent();
      model.dispose();
    });
    const colors = readColors();
    this.models = replay.cars.map((car, k) => {
      this.labels[k].textContent = car.code;
      return new CarModel(colors.cars[k], car.compound);
    });
    this.build();
    this.paint(colors);
    this.resize();
  }

  /** Farben setzen, auch nach einem Wechsel zwischen hell und dunkel. */
  paint(colors) {
    this.models.forEach((model, k) => model.materials.paint.color.set(colors.cars[k]));
  }

  /** Federweg in Metern gegenüber dem stehenden Auto. */
  travel(load, wheel) {
    const { restLoads, stiffness } = this.replay.vehicle;
    return (load - restLoads[wheel]) / stiffness / 1000;
  }

  /** Lenkwinkel, den ein Auto für diesen Kurvenradius mindestens braucht. */
  steering(state) {
    const speed = state.speed / 3.6;
    return speed > 5 ? Math.atan((2 * AXLE * state.gLat * GRAVITY) / speed ** 2) : 0;
  }

  resize() {
    const { clientWidth: width, clientHeight: height } = this.root;
    if (!width || !height || !this.models.length) return;
    this.renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
    this.renderer.setSize(width, height);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.frame();
    this.render();
  }

  render() {
    this.renderer.render(this.scene, this.camera);
    this.placeLabels();
  }

  placeLabels() {
    const { clientWidth: width, clientHeight: height } = this.root;
    const placed = [];
    this.anchors.forEach((anchor, k) => {
      const label = this.labels[k];
      const at = anchor.clone().project(this.camera);
      const [w, h] = [label.offsetWidth, label.offsetHeight];
      const x = ((at.x + 1) / 2) * width - w / 2;
      let y = ((1 - at.y) / 2) * height - h;
      // Liegen beide Schilder übereinander, rutscht das zweite nach oben.
      const taken = placed.find((other) => Math.abs(other.x - x) < w && Math.abs(other.y - y) < h);
      if (taken) y = taken.y - h - 2;
      placed.push({ x, y });
      const visible = at.z < 1 && x > -w && x < width && y > -2 * h && y < height;
      label.style.visibility = visible ? "visible" : "hidden";
      const inside = (v, size) => Math.min(Math.max(v, 0), Math.max(size, 0));
      label.style.transform = `translate(${inside(x, width - w)}px, ${inside(y, height - h)}px)`;
    });
  }
}
