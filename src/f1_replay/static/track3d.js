/** Die echte Strecke mit ihren Höhen, gesehen vom Verfolger oder von TV-Kameras. */
import * as THREE from "three";
import { Course, HALF_WIDTH } from "./course.js";
import { Stage } from "./stage.js";
import { canvasTexture, grain } from "./textures.js";

const SUN = new THREE.Vector3(0.5, 0.75, 0.35).normalize();
const SIDE_BY_SIDE = 1.35; // Meter, die gleichauf fahrende Autos zur Seite rücken
const CAR_ROOM = HALF_WIDTH - 1.2; // Meter von der Mitte, bei denen die Räder noch auf der Straße sind
const VERGE = 3; // Meter Böschung neben der Fahrbahn
const SHOT = 5.5; // Sekunden, die eine TV-Kamera im Bild bleibt
const HAZE = "#cddbe4";

const smoothstep = (a, b, v) => {
  const u = Math.min(Math.max((v - a) / (b - a), 0), 1);
  return u * u * (3 - 2 * u);
};
/** Karte (x nach Osten, y nach Norden, z Höhe) in Szene (y nach oben). */
const place = ({ x, y, z }, lift = 0) => new THREE.Vector3(x, z + lift, -y);

export class TrackView extends Stage {
  constructor(root) {
    super(root, "3D-Ansicht der Strecke mit beiden Autos", 5);
    this.follow = 0;
    this.shot = "chase";
    this.setShadowRange(32, 70);
    this.sun.intensity = 2.8;
    this.sun.shadow.normalBias = 0.04;
    this.scene.fog = new THREE.Fog(HAZE, 250, 2600);
    this.sky = buildSky();
    this.world = new THREE.Group();
    this.scene.add(this.sky, this.world);
    this.materials = buildMaterials();
  }

  setCamera({ follow = this.follow, shot = this.shot }) {
    Object.assign(this, { follow, shot });
    if (this.last) this.draw(...this.last);
  }

  build() {
    this.world.traverse((node) => node.geometry?.dispose());
    this.world.clear();
    this.course = new Course(this.replay.track);
    this.buildGround();
    this.buildRoad();
    this.buildPitLane();
    this.world.add(...this.models.map((model) => model.group));
    this.shots = this.planShots();
  }

  paint(colors) {
    super.paint(colors);
    this.buildSpeedLine(colors);
  }

  add(geometry, material, { cast = false } = {}) {
    const mesh = new THREE.Mesh(geometry, this.materials[material]);
    mesh.receiveShadow = true;
    mesh.castShadow = cast;
    this.world.add(mesh);
    return mesh;
  }

  buildGround() {
    const { x, y, cell, cols, rows, heights } = this.course.terrain;
    const position = new Float32Array(cols * rows * 3);
    const index = [];
    for (let j = 0; j < rows; j++) {
      for (let i = 0; i < cols; i++) {
        const at = j * cols + i;
        position.set([x + i * cell, heights[at], -(y + j * cell)], at * 3);
        if (i === cols - 1 || j === rows - 1) continue;
        index.push(at, at + 1, at + cols, at + cols + 1, at + cols, at + 1);
      }
    }
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(position, 3));
    geometry.setIndex(index);
    this.add(meadow(geometry), "grass");
  }

  /**
   * Band entlang der Strecke. ``profile`` nennt von links nach rechts [Abstand zur
   * Mitte, Höhe über der Fahrbahn]; beide dürfen vom Punkt abhängen.
   */
  ribbon(from, to, profile, tile, keep = null) {
    const { course } = this;
    const position = [];
    const uv = [];
    const index = [];
    const columns = profile.length;
    // Die Musterlänge so anpassen, dass sie an der Ziellinie aufgeht.
    const repeat = course.length / Math.max(Math.round(course.length / tile), 1);
    for (let i = from; i <= to; i++) {
      const p = course.wrap(i);
      profile.forEach(([offset, lift], c) => {
        const [side, above] = [offset, lift].map((v) => (typeof v === "function" ? v(p) : v));
        const height = course.z[p] + course.rise(course.slope[p], side) + above;
        position.push(course.x[p] + course.nx[p] * side, height, -(course.y[p] + course.ny[p] * side));
        uv.push((i * course.step) / repeat, 1 - c / (columns - 1));
      });
      if (i === to || (keep && !keep(p))) continue;
      const row = (i - from) * columns;
      for (let c = row; c < row + columns - 1; c++) {
        index.push(c, c + 1, c + columns, c + 1, c + columns + 1, c + columns);
      }
    }
    return strip(position, uv, index);
  }

  buildRoad() {
    const { course } = this;
    const all = [0, course.n];
    const bridge = Uint8Array.from({ length: course.n }, (_, i) => course.isBridge(i));
    this.add(this.ribbon(...all, [[HALF_WIDTH, 0], [-HALF_WIDTH, 0]], 12), "road");
    const onLine = (d) => (i) => course.line[i] + d;
    this.add(this.ribbon(...all, [[onLine(1.5), 0.005], [onLine(-1.5), 0.005]], 12), "rubber");
    // Der hohe Rand einer überhöhten Kurve bekommt einen Damm bis hinunter zum Gelände.
    const dam = (side) => (i) => Math.max(-side * course.slope[i], 0) * 2 * HALF_WIDTH;
    const [left, right] = [dam(1), dam(-1)];
    const foot = (height) => [(i) => HALF_WIDTH + VERGE + 0.8 * height(i), (i) => -0.95 - 1.15 * height(i)];
    const grass = (i) => !bridge[i];
    // Gleiches Muster und gleiches Licht wie das Gelände: Der Übergang bleibt unsichtbar.
    this.add(meadow(this.ribbon(...all, [foot(left), [HALF_WIDTH, 0]], 1, grass)), "grass");
    this.add(meadow(this.ribbon(...all, [[-HALF_WIDTH, 0], [(i) => -foot(right)[0](i), foot(right)[1]]], 1, grass)), "grass");
    if (bridge.some(Boolean)) {
      const deck = [[HALF_WIDTH, 0.02], [HALF_WIDTH + 0.4, 0.02], [HALF_WIDTH + 0.4, -1.1], [-HALF_WIDTH - 0.4, -1.1], [-HALF_WIDTH - 0.4, 0.02], [-HALF_WIDTH, 0.02]];
      this.add(this.ribbon(...all, deck, 12, (i) => bridge[i]), "concrete", { cast: true });
    }
    for (const { side, from, to } of course.kerbs()) {
      const edges = [HALF_WIDTH + 0.75, HALF_WIDTH - 0.35].map((d) => [d * side, 0.02]);
      this.add(this.ribbon(from, to, side > 0 ? edges : edges.reverse(), 3), "kerb");
    }
    // Ziellinie kariert, Sektorgrenzen als weiße Striche
    this.addLine(0, 1.2, "finish");
    this.replay.track.sectors?.forEach((s) => this.addLine(s, 0.4, "white"));
  }

  addLine(s, width, material) {
    const position = [];
    for (const d of [-width / 2, width / 2]) {
      for (const offset of [HALF_WIDTH, -HALF_WIDTH]) position.push(...place(this.course.beside(s + d, offset), 0.01));
    }
    this.add(strip(position, [0, 0, 0, 1, 1, 0, 1, 1], [0, 1, 2, 1, 3, 2]), material);
  }

  /** Farbiges Band auf der Fahrlinie: wer im Abschnitt schneller war, wie auf der Karte. */
  buildSpeedLine(colors) {
    this.speedLine?.removeFromParent();
    this.speedLine?.geometry.dispose();
    const { course } = this;
    const half = 0.16;
    const geometry = this.ribbon(0, course.n, [[(i) => course.line[i] + half, 0.01], [(i) => course.line[i] - half, 0.01]], 12);
    const tint = [];
    let k = 0;
    const { segments } = this.replay;
    for (let i = 0; i <= course.n; i++) {
      while (k < segments.length - 1 && i * course.step > segments[k].to) k++;
      const { faster } = segments[k];
      const { r, g, b } = new THREE.Color(colors.road[faster ?? 0]);
      const opacity = faster === null ? 0 : 1; // gleich schnell: kein Band
      tint.push(r, g, b, opacity, r, g, b, opacity);
    }
    geometry.setAttribute("color", new THREE.Float32BufferAttribute(tint, 4));
    this.speedLine = this.add(geometry, "speed");
  }

  /** Boxengasse, soweit eines der Autos sie in dieser Runde benutzt. */
  buildPitLane() {
    const paved = [];
    for (const car of this.scenes[0].cars) {
      let lane = [];
      const flush = () => {
        if (lane.length > 3) this.add(laneStrip(lane), "pit");
        paved.push(...lane);
        lane = [];
      };
      car.x.forEach((x, i) => {
        const y = car.y[i];
        const s = car.progress[i];
        const middle = this.course.beside(s, 0);
        const last = lane.at(-1);
        if (Math.hypot(x - middle.x, y - middle.y) < 3) return flush();
        if (last && Math.hypot(x - last.x, y - last.y) < 2) return;
        if (!lane.length && paved.some((p) => Math.hypot(p.x - x, p.y - y) < 4)) return;
        lane.push({ x, y, z: this.course.height(s, this.course.across(s, x, y)) });
      });
      flush();
    }
  }

  /**
   * TV-Kameras gleichmäßig über die Rundenzeit verteilt: auf schnellen Stücken weiter
   * auseinander, damit jede Einstellung gleich lang dauert. Sie stehen außen an der Kurve.
   */
  planShots() {
    const { course } = this;
    const [ghost] = this.scenes;
    const lap = this.replay.cars[0].lapTime;
    const count = Math.max(Math.round(lap / SHOT), 4);
    const at = (t) => ghost.car(0, t).progress;
    return Array.from({ length: count }, (_, j) => {
      const from = j ? at((j * lap) / count) : 0;
      const until = j === count - 1 ? course.length : at(((j + 1) * lap) / count);
      const s = from + 0.7 * (until - from);
      let turn = 0;
      for (let d = -50; d <= 50; d += 5) turn += course.at(course.bend, s + d);
      const outside = Math.abs(turn) > 0.004 ? -Math.sign(turn) : j % 2 ? 1 : -1;
      // Nicht auf einem anderen Teil der Strecke und mit freiem Blick auf das ganze Stück
      const spots = [20, 15, -20, -15, 11, -11].map((d) => course.beside(s, d * outside));
      const spot = spots.find(({ x, y }) => course.distanceTo(x, y) > 9) ?? spots[0];
      const base = Math.max(spot.z, course.ground(spot.x, spot.y));
      const height = [4, 7, 11, 16, 22].find((h) => this.sees({ ...spot, z: base + h }, from, until)) ?? 22;
      return { until, position: place({ ...spot, z: base + height }) };
    });
  }

  sees(eye, from, until) {
    const { course } = this;
    for (let i = 0; i <= 8; i++) {
      const car = course.beside(from + (i / 8) * (until - from), 0);
      for (let u = 0.06; u < 0.95; u += 0.06) {
        const ray = eye.z + (car.z + 0.8 - eye.z) * u;
        if (course.ground(eye.x + (car.x - eye.x) * u, eye.y + (car.y - eye.y) * u) > ray) return false;
      }
    }
    return true;
  }

  // -- Zeichnen ---------------------------------------------------------------------------

  draw(scene, t, pace = 1) {
    this.last = [scene, t, pace];
    const states = [scene.car(0, t), scene.car(1, t)];
    // Meter, die Auto A vor Auto B liegt
    const ahead = this.course.between(states[1].progress, states[0].progress);
    // Gleichauf fahren die Autos nebeneinander, sonst beide auf der Fahrlinie.
    const apart = SIDE_BY_SIDE * (1 - smoothstep(6, 18, Math.abs(ahead)));
    const spots = states.map((state, k) => this.locate(state, k ? -apart : apart));
    spots.forEach((spot, k) => this.putCar(spot, states[k], k));

    const me = this.follow;
    const separation = spots[0].at.distanceTo(spots[1].at);
    if (this.shot === "tv") this.aimTv(states[me], spots[me].at, spots[1 - me].at, separation);
    else this.aimChase(states[me], spots[me], me ? -ahead : ahead);
    this.sky.position.copy(this.camera.position);

    const focus = spots[me].at.clone();
    if (separation < 40) focus.lerp(spots[1 - me].at, 0.5);
    this.sun.position.copy(focus).addScaledVector(SUN, 70);
    this.sun.target.position.copy(focus);
    this.anchors = spots.map(({ at }) => at.clone().setY(at.y + 1.4));
    this.render();
  }

  /** Ort und Ausrichtung eines Autos, in der Boxengasse neben der Strecke. */
  locate(state, shift) {
    const { course } = this;
    const middle = course.beside(state.progress, 0);
    const aside = { x: state.x - middle.x, y: state.y - middle.y };
    const away = Math.hypot(aside.x, aside.y);
    const onTrack = 1 - smoothstep(0.5, 6, away);
    // Nebeneinander rücken beide so weit nach innen, dass keines im Gras fährt.
    const room = CAR_ROOM - Math.abs(shift);
    const beside = course.across(state.progress, state.x, state.y);
    const path = (s) => {
      const line = Math.min(Math.max(course.at(course.line, s), -room), room);
      const offset = (line + shift) * onTrack;
      const point = course.beside(s, offset);
      return place({ x: point.x + aside.x, y: point.y + aside.y, z: course.height(s, offset + beside) });
    };
    // Über acht Meter gemittelt, sonst dreht das Auto an jedem Streckenpunkt ruckartig.
    const forward = path(state.progress + 4).sub(path(state.progress - 4)).normalize();
    if (away > 0.5) {
      const climb = forward.y;
      const lane = new THREE.Vector3(Math.cos(state.heading), 0, -Math.sin(state.heading));
      forward.lerp(lane, 1 - onTrack).setY(climb).normalize();
    }
    return { at: path(state.progress), forward, onTrack };
  }

  putCar({ at, forward, onTrack }, state, k) {
    const { group } = this.models[k];
    const right = forward.clone().cross(new THREE.Vector3(0, 1, 0)).normalize();
    // In überhöhten Kurven steht das Auto schräg wie die Fahrbahn.
    right.applyAxisAngle(forward, -Math.atan(this.course.at(this.course.slope, state.progress)) * onTrack);
    const up = right.clone().cross(forward);
    group.position.copy(at);
    group.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(forward, up, right));
    this.pose(k, state);
  }

  /** ``behind``: Meter, die das andere Auto hinter dem verfolgten liegt, sonst negativ. */
  aimChase(state, { at, forward, onTrack }, behind) {
    const { course, camera } = this;
    // Dicht dahinter fährt das andere Auto: so weit zurück, dass beide im Bild sind.
    const closeBy = smoothstep(0, 4, behind) * (1 - smoothstep(20, 34, behind));
    const distance = 8 + Math.min(Math.max(behind, 0), 20) * closeBy;
    const s = state.progress;
    // Etwas näher an der Mitte als das Auto, auf einer Schräge aber nicht höher als dort.
    const lane = course.across(s, at.x, -at.z);
    const spot = (where) => {
      const point = course.beside(where, course.at(course.line, where) * 0.7);
      return { ...point, z: course.height(where, lane) };
    };
    const eye = place(spot(s - distance), 2.5 + 0.05 * distance);
    const aim = place(spot(s + 14), 0.9);
    // In der Boxengasse liegt die Strecke daneben: dort direkt am Auto ausrichten.
    eye.lerp(at.clone().addScaledVector(forward, -distance).setY(at.y + 2.9), 1 - onTrack);
    aim.lerp(at.clone().addScaledVector(forward, 14).setY(at.y + 0.9), 1 - onTrack);
    // Mit dem Tempo weitet sich der Blick, im Hochformat grundsätzlich.
    const wide = 48 + 14 * (state.speed / 330);
    this.look(eye, aim, camera.aspect < 1 ? wide * 1.25 : wide, 0.8);
  }

  aimTv(state, at, other, separation) {
    const s = ((state.progress % this.course.length) + this.course.length) % this.course.length;
    const { position } = this.shots.find(({ until }) => s < until) ?? this.shots[0];
    // Fahren beide nah beieinander, zeigt die Kamera beide.
    const both = 1 - smoothstep(28, 55, separation);
    const aim = at.clone().lerp(other, both * 0.5);
    aim.y += 0.7;
    const size = 5 + (both * separation) / 2;
    const distance = position.distanceTo(aim);
    const angle = (2 * Math.atan(size / Math.min(this.camera.aspect, 1.4) / distance) * 180) / Math.PI;
    this.look(position, aim, Math.min(Math.max(angle, 3), 60), Math.min(distance * 0.2, 4));
  }

  look(eye, aim, angle, near) {
    const { camera } = this;
    camera.position.copy(eye);
    camera.lookAt(aim);
    Object.assign(camera, { fov: angle, near, far: 5000 });
    camera.updateProjectionMatrix();
    camera.updateMatrixWorld();
  }

  frame() {
    if (this.last) this.draw(...this.last);
  }
}

function strip(position, uv, index) {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(position, 3));
  geometry.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2));
  geometry.setIndex(index);
  geometry.computeVertexNormals();
  return geometry;
}

/** Legt das Wiesenmuster nach Himmelsrichtung über eine Fläche, egal wie sie liegt. */
function meadow(geometry) {
  const { array, count } = geometry.getAttribute("position");
  const uv = new Float32Array(count * 2);
  const normal = new Float32Array(count * 3);
  for (let i = 0; i < count; i++) {
    uv.set([array[i * 3] / 48, array[i * 3 + 2] / 48], i * 2);
    normal[i * 3 + 1] = 1;
  }
  geometry.setAttribute("uv", new THREE.BufferAttribute(uv, 2));
  geometry.setAttribute("normal", new THREE.BufferAttribute(normal, 3));
  return geometry;
}

/** Fünf Meter breiter Weg durch gefahrene Punkte, mit Böschung an beiden Seiten. */
function laneStrip(points) {
  const profile = [[3.6, -0.95], [2.5, 0], [-2.5, 0], [-3.6, -0.95]];
  const position = [];
  const uv = [];
  const index = [];
  let along = 0;
  points.forEach((point, i) => {
    const [a, b] = [points[Math.max(i - 1, 0)], points[Math.min(i + 1, points.length - 1)]];
    const norm = Math.hypot(b.x - a.x, b.y - a.y) || 1;
    const [nx, ny] = [-(b.y - a.y) / norm, (b.x - a.x) / norm];
    if (i) along += Math.hypot(point.x - points[i - 1].x, point.y - points[i - 1].y);
    for (const [offset, lift] of profile) {
      position.push(...place({ x: point.x + nx * offset, y: point.y + ny * offset, z: point.z }, lift - 0.02));
      uv.push(along / 12, 0.5 + offset / 12);
    }
    if (!i) return;
    const row = (i - 1) * profile.length;
    for (let c = row; c < row + profile.length - 1; c++) {
      index.push(c, c + 1, c + profile.length, c + 1, c + profile.length + 1, c + profile.length);
    }
  });
  return strip(position, uv, index);
}

function buildSky() {
  const map = canvasTexture(4, 256, (ctx, w, h) => {
    const gradient = ctx.createLinearGradient(0, 0, 0, h);
    [[0, "#6fa3d3"], [0.35, "#a9cae3"], [0.5, HAZE], [1, HAZE]].forEach(([at, color]) => gradient.addColorStop(at, color));
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, w, h);
  }, { repeat: false });
  const material = new THREE.MeshBasicMaterial({ map, side: THREE.BackSide, fog: false, depthWrite: false, toneMapped: false });
  const sky = new THREE.Mesh(new THREE.SphereGeometry(3000, 24, 32), material);
  sky.renderOrder = -1;
  return sky;
}

function buildMaterials() {
  const flat = (options) => new THREE.MeshStandardMaterial({ roughness: 1, ...options });
  // Bänder auf der Fahrbahn: vorn in der Tiefe, damit sie aus der Ferne nicht flimmern.
  const layer = (order, options) =>
    flat({ polygonOffset: true, polygonOffsetFactor: -order, polygonOffsetUnits: -order * 4, ...options });
  const plain = (color, amount) =>
    canvasTexture(512, 512, (ctx, w, h) => {
      ctx.fillStyle = color;
      ctx.fillRect(0, 0, w, h);
      grain(ctx, w, h, amount, 3);
    });
  const stripes = (width, height, colors) =>
    canvasTexture(width, height, (ctx, w, h) => {
      colors.forEach((color, i) => {
        ctx.fillStyle = color;
        ctx.fillRect((i * w) / colors.length, 0, w / colors.length, h);
      });
    });
  // Mähstreifen, damit man auch neben der Strecke das Tempo sieht
  const grass = canvasTexture(1024, 1024, (ctx, w, h) => {
    ctx.fillStyle = "#4c6b36";
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = "#557640";
    for (let i = 0; i < 4; i++) ctx.fillRect((i * w) / 4, 0, w / 8, h);
    grain(ctx, w, h, 26000, 4, 0.07);
  });
  const asphalt = canvasTexture(1024, 1024, (ctx, w, h) => {
    ctx.fillStyle = "#4b4f54";
    ctx.fillRect(0, 0, w, h);
    grain(ctx, w, h, 60000);
    ctx.fillStyle = "rgb(0 0 0 / .12)";
    ctx.fillRect(0, 0, 5, h);
    ctx.fillStyle = "#e9ebec";
    for (const y of [14, h - 30]) ctx.fillRect(0, y, w, 16);
  });
  const rubber = canvasTexture(4, 64, (ctx, w, h) => {
    const gradient = ctx.createLinearGradient(0, 0, 0, h);
    [[0, 0], [0.35, 0.34], [0.65, 0.34], [1, 0]].forEach(([at, a]) => gradient.addColorStop(at, `rgb(20 20 22 / ${a})`));
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, w, h);
  });
  const check = canvasTexture(64, 640, (ctx, w, h) => {
    ctx.fillStyle = "#f2f2f2";
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = "#17191b";
    for (let row = 0; row < 20; row++) ctx.fillRect(((row % 2) * w) / 2, (row * h) / 20, w / 2, h / 20);
  });
  return {
    grass: flat({ map: grass }),
    road: flat({ map: asphalt }),
    pit: flat({ map: plain("#565a5f", 9000) }),
    concrete: flat({ color: "#9aa0a3", side: THREE.DoubleSide, flatShading: true }),
    rubber: layer(1, { map: rubber, transparent: true, depthWrite: false }),
    kerb: layer(2, { map: stripes(64, 8, ["#c8362f", "#eceae6"]), roughness: 0.7 }),
    finish: layer(3, { map: check }),
    white: layer(3, { color: "#eef0f1" }),
    speed: layer(4, { vertexColors: true, transparent: true, opacity: 0.9, depthWrite: false }),
  };
}
