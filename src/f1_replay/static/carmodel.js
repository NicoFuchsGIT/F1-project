/**
 * Formelauto aus einfachen Flächen. Die Form ist für alle Teams gleich, die Lackierung nicht.
 * Maße in Metern: x nach vorn, y nach oben, z nach rechts. Der Ursprung liegt auf der
 * Straße in der Mitte zwischen den Achsen.
 */
import * as THREE from "three";

export const AXLE = 1.8; // Abstand jeder Achse von der Mitte
export const WHEEL_RADIUS = 0.36;
const FRONT = { x: AXLE, z: 0.84, width: 0.31 };
const REAR = { x: -AXLE, z: 0.79, width: 0.41 };
const TYRE_COLORS = {
  SOFT: "#e0322b",
  MEDIUM: "#e8c020",
  HARD: "#e9e9e9",
  INTERMEDIATE: "#3aa845",
  WET: "#2f7fd6",
};

/** Haut über Ringe aus gleich vielen Punkten, vorn und hinten geschlossen. */
function skin(rings) {
  const n = rings[0].length;
  const position = [];
  const index = [];
  for (const ring of rings) for (const p of ring) position.push(p.x, p.y, p.z);
  for (let i = 0; i < rings.length - 1; i++) {
    for (let j = 0; j < n; j++) {
      const [a, b] = [i * n + j, i * n + ((j + 1) % n)];
      index.push(a, a + n, b, b, a + n, b + n);
    }
  }
  for (const i of [0, rings.length - 1]) {
    // Eigene Punkte für den Deckel, damit seine Kante scharf bleibt.
    const base = position.length / 3;
    const centre = rings[i].reduce((sum, p) => sum.add(p), new THREE.Vector3()).divideScalar(n);
    for (const p of [centre, ...rings[i]]) position.push(p.x, p.y, p.z);
    for (let j = 0; j < n; j++) index.push(base, base + 1 + j, base + 1 + ((j + 1) % n));
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(position, 3));
  geometry.setIndex(index);
  geometry.computeVertexNormals();
  return geometry;
}

/** Karosserieteil aus Querschnitten [x, y, z, halbe Breite, halbe Höhe, Eckigkeit]. */
function hull(sections, { steps = 8, segments = 32 } = {}) {
  const smooth = (i, u, k) => {
    const at = (j) => sections[Math.min(Math.max(j, 0), sections.length - 1)][k];
    const [a, b, c, d] = [at(i - 1), at(i), at(i + 1), at(i + 2)];
    return b + 0.5 * u * (c - a + u * (2 * a - 5 * b + 4 * c - d + u * (3 * (b - c) + d - a)));
  };
  const rings = [];
  for (let i = 0; i < sections.length - 1; i++) {
    for (let step = 0; step < steps + (i === sections.length - 2 ? 1 : 0); step++) {
      const [x, y, z, w, h, p] = [0, 1, 2, 3, 4, 5].map((k) => smooth(i, step / steps, k));
      rings.push(
        Array.from({ length: segments }, (_, j) => {
          const angle = (j / segments) * 2 * Math.PI;
          const [c, s] = [Math.cos(angle), Math.sin(angle)];
          const bulge = (v) => Math.sign(v) * Math.abs(v) ** (2 / p);
          return new THREE.Vector3(x, y + bulge(s) * Math.max(h, 0.004), z + bulge(c) * Math.max(w, 0.004));
        }),
      );
    }
  }
  return skin(rings);
}

/** Flügel aus Stationen { z, x, y, chord, angle }; x ist die Vorderkante. */
function wing(stations, thickness = 0.09) {
  const outline = [];
  for (let i = 0; i <= 10; i++) outline.push([i / 10, 1]);
  for (let i = 9; i > 0; i--) outline.push([i / 10, -1]);
  return skin(
    stations.map(({ z, x, y, chord, angle }) =>
      outline.map(([u, side]) => {
        const half = thickness * chord * 1.6 * Math.sqrt(u) * (1 - u) + 0.0035;
        const camber = -0.28 * chord * u * (1 - u); // nach unten gewölbt: drückt nach unten
        const [along, up] = [-u * chord, camber + side * half];
        const [c, s] = [Math.cos(angle), Math.sin(angle)];
        return new THREE.Vector3(x + along * c + up * s, y - along * s + up * c, z);
      }),
    ),
  );
}

function plate(points, thickness) {
  const shape = new THREE.Shape(points.map(([x, y]) => new THREE.Vector2(x, y)));
  const geometry = new THREE.ExtrudeGeometry(shape, { depth: thickness, bevelEnabled: false });
  return geometry.translate(0, 0, -thickness / 2);
}

function tube(points, radius, closed = false) {
  const curve = new THREE.CatmullRomCurve3(points.map((p) => new THREE.Vector3(...p)), closed);
  return new THREE.TubeGeometry(curve, 48, radius, 10, closed);
}

/** Stange zwischen zwei Punkten, die sich jederzeit neu ausrichten lässt. */
class Rod {
  constructor(material, radius) {
    this.mesh = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius, 1, 8), material);
    this.mesh.castShadow = true;
  }

  span(from, to) {
    const axis = to.clone().sub(from);
    this.mesh.position.copy(from).addScaledVector(axis, 0.5);
    this.mesh.scale.set(1, axis.length(), 1);
    this.mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), axis.normalize());
  }
}

export class CarModel {
  constructor(compound) {
    this.group = new THREE.Group(); // steht auf der Straße
    this.body = new THREE.Group(); // alles Gefederte
    this.group.add(this.body);
    const lacquer = () =>
      new THREE.MeshPhysicalMaterial({
        roughness: 0.38, metalness: 0.05, clearcoat: 0.8, clearcoatRoughness: 0.15, side: THREE.DoubleSide,
      });
    this.materials = {
      main: lacquer(),
      second: lacquer(),
      trim: lacquer(),
      cover: lacquer(),
      carbon: new THREE.MeshStandardMaterial({ color: "#1d2023", roughness: 0.5, metalness: 0.2, side: THREE.DoubleSide }),
      metal: new THREE.MeshStandardMaterial({ color: "#5c6469", roughness: 0.4, metalness: 0.6 }),
      rubber: new THREE.MeshStandardMaterial({ color: "#1b1b1d", roughness: 0.95 }),
      stripe: new THREE.MeshStandardMaterial({ color: TYRE_COLORS[compound] ?? "#9a9a9a", roughness: 0.7 }),
      helmet: new THREE.MeshPhysicalMaterial({ color: "#f1f1ee", roughness: 0.3, clearcoat: 1 }),
      visor: new THREE.MeshPhysicalMaterial({ color: "#111418", roughness: 0.1, clearcoat: 1 }),
    };
    this.buildBody();
    this.buildFloor();
    this.buildFrontWing();
    this.buildRearWing();
    this.buildWheels();
    this.setPose({ travel: [0, 0, 0, 0], lift: 0, steer: 0, roll: 0, drs: false });
  }

  setLivery(livery) {
    for (const part of ["main", "second", "trim"]) this.materials[part].color.set(livery[part]);
    this.materials.cover.color.set(livery[livery.cover]);
  }

  add(geometry, material, parent = this.body) {
    const mesh = new THREE.Mesh(geometry, this.materials[material]);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    parent.add(mesh);
    return mesh;
  }

  buildBody() {
    this.add(
      hull([
        [2.8, 0.24, 0, 0.09, 0.035, 2.4],
        [2.55, 0.28, 0, 0.115, 0.065, 2.6],
        [2.1, 0.36, 0, 0.15, 0.11, 3],
        [1.6, 0.43, 0, 0.19, 0.155, 3.4],
      ]),
      "second",
    );
    // Monocoque und Cockpit
    this.add(
      hull([
        [1.6, 0.43, 0, 0.19, 0.155, 3.4],
        [1.05, 0.45, 0, 0.25, 0.19, 3.6],
        [0.5, 0.43, 0, 0.31, 0.215, 3.6],
        [-0.1, 0.42, 0, 0.34, 0.24, 3.4],
        [-0.6, 0.4, 0, 0.32, 0.25, 3],
      ]),
      "main",
    );
    // Lufteinlass über dem Kopf und Motorabdeckung
    this.add(
      hull([
        [-0.3, 0.79, 0, 0.115, 0.115, 2.6],
        [-0.5, 0.75, 0, 0.14, 0.16, 2.5],
        [-0.95, 0.62, 0, 0.18, 0.24, 2.3],
        [-1.5, 0.48, 0, 0.17, 0.21, 2.2],
        [-2.05, 0.38, 0, 0.1, 0.12, 2.2],
        [-2.4, 0.35, 0, 0.05, 0.06, 2],
      ]),
      "cover",
    );
    this.add(hull([[-0.285, 0.79, 0, 0.09, 0.085, 2.6], [-0.36, 0.79, 0, 0.08, 0.075, 2.6]]), "carbon");
    this.add(plate([[-0.75, 0.84], [-1.45, 0.7], [-2.2, 0.62], [-2.25, 0.42], [-1.4, 0.5]], 0.012), "second");
    for (const side of [-1, 1]) {
      // Seitenkasten mit Einlass
      this.add(
        hull([
          [0.52, 0.5, side * 0.5, 0.2, 0.105, 4],
          [0.3, 0.46, side * 0.52, 0.23, 0.15, 3.6],
          [-0.3, 0.41, side * 0.5, 0.25, 0.18, 3],
          [-0.95, 0.33, side * 0.38, 0.23, 0.15, 2.6],
          [-1.55, 0.25, side * 0.22, 0.15, 0.1, 2.3],
          [-1.95, 0.22, side * 0.12, 0.07, 0.05, 2],
        ]),
        "main",
      );
      this.add(hull([[0.535, 0.505, side * 0.505, 0.17, 0.078, 4], [0.45, 0.5, side * 0.505, 0.16, 0.07, 4]]), "carbon");
      // Spiegel
      this.add(hull([[0.78, 0.735, side * 0.56, 0.085, 0.03, 3], [0.7, 0.735, side * 0.56, 0.09, 0.035, 3]]), "trim");
      this.add(tube([[0.74, 0.71, side * 0.52], [0.72, 0.65, side * 0.4], [0.7, 0.6, side * 0.28]], 0.008), "carbon");
    }
    // Cockpitöffnung, Helm und Halo
    const opening = this.add(new THREE.SphereGeometry(1, 32, 16), "carbon");
    opening.scale.set(0.46, 0.05, 0.225);
    opening.position.set(0.28, 0.655, 0);
    opening.rotation.z = 0.02;
    const helmet = this.add(new THREE.SphereGeometry(0.135, 32, 24), "helmet");
    helmet.scale.set(1.12, 1, 0.95);
    helmet.position.set(0.1, 0.745, 0);
    const visor = this.add(new THREE.SphereGeometry(0.138, 32, 12, Math.PI * 0.68, Math.PI * 0.64, 1.15, 0.55), "visor");
    visor.scale.copy(helmet.scale);
    visor.position.copy(helmet.position);
    this.add(
      tube(
        [[-0.48, 0.56, -0.25], [-0.22, 0.72, -0.28], [0.1, 0.83, -0.29], [0.5, 0.86, -0.2], [0.74, 0.845, 0], [0.5, 0.86, 0.2], [0.1, 0.83, 0.29], [-0.22, 0.72, 0.28], [-0.48, 0.56, 0.25]],
        0.027,
      ),
      "trim",
    );
    this.add(tube([[0.74, 0.845, 0], [0.86, 0.75, 0], [1.0, 0.62, 0]], 0.022), "trim");
  }

  buildFloor() {
    const outline = [
      [1.15, 0.24], [0.95, 0.46], [0.55, 0.72], [-0.3, 0.78], [-1.15, 0.76], [-1.38, 0.52], [-2.0, 0.5], [-2.28, 0.48],
    ];
    const both = [...outline, ...outline.map(([x, z]) => [x, -z]).reverse()];
    const floor = this.add(plate(both, 0.03), "carbon");
    floor.rotation.x = Math.PI / 2;
    floor.position.y = 0.075;
    // Diffusor steigt nach hinten an
    const diffuser = this.add(new THREE.BoxGeometry(0.62, 0.02, 0.96), "carbon");
    diffuser.position.set(-2.12, 0.165, 0);
    diffuser.rotation.z = -0.3;
    for (const z of [-0.47, -0.16, 0.16, 0.47]) {
      this.add(plate([[-1.8, 0.09], [-2.42, 0.09], [-2.42, 0.25], [-2.1, 0.2]], 0.012), "carbon").position.z = z;
    }
    for (const side of [-1, 1]) {
      this.add(plate([[0.95, 0.09], [0.1, 0.09], [0.2, 0.17], [0.8, 0.2]], 0.012), "carbon").position.z = side * 0.72;
    }
    const light = this.add(new THREE.BoxGeometry(0.03, 0.09, 0.05), "metal");
    light.position.set(-2.44, 0.35, 0);
  }

  buildFrontWing() {
    const elements = [
      { x: 2.86, y: 0.115, chord: 0.26, angle: 0.05 },
      { x: 2.64, y: 0.145, chord: 0.17, angle: 0.26 },
      { x: 2.5, y: 0.19, chord: 0.15, angle: 0.44 },
      { x: 2.38, y: 0.25, chord: 0.13, angle: 0.6 },
    ];
    elements.forEach(({ x, y, chord, angle }, i) => {
      const stations = [];
      for (let k = -12; k <= 12; k++) {
        const u = k / 12;
        // Außen nach hinten gezogen, in der Mitte an der Nase leicht angehoben
        stations.push({
          z: u * 0.96,
          x: x - 0.16 * u * u,
          y: y + 0.045 * Math.exp(-((u / 0.22) ** 2)),
          chord: chord * (1 - 0.18 * Math.abs(u)),
          angle: angle * (0.75 + 0.35 * Math.sin(Math.min(Math.abs(u) * 1.35, 1) * Math.PI)),
        });
      }
      this.add(wing(stations), i < 2 ? "carbon" : "main");
    });
    for (const side of [-1, 1]) {
      const end = this.add(plate([[2.76, 0.07], [2.18, 0.07], [2.16, 0.32], [2.4, 0.34], [2.7, 0.17]], 0.014), "trim");
      end.position.z = side * 0.965;
    }
  }

  buildRearWing() {
    const straight = (chord) => [-0.47, -0.3, 0, 0.3, 0.47].map((z) => ({ z, x: 0, y: 0, chord, angle: 0 }));
    const main = this.add(wing(straight(0.3), 0.08), "carbon");
    main.position.set(-2.24, 0.79, 0);
    main.rotation.z = -0.16;
    // Die Klappe dreht um ihre Hinterkante: Bei offenem DRS hebt sich die Vorderkante.
    this.flap = new THREE.Group();
    this.flap.position.set(-2.62, 0.945, 0);
    this.body.add(this.flap);
    this.add(wing(straight(0.2), 0.07), "second", this.flap).position.x = 0.2;
    const beam = this.add(wing(straight(0.17), 0.08), "carbon");
    beam.position.set(-2.3, 0.42, 0);
    beam.rotation.z = -0.3;
    for (const side of [-1, 1]) {
      const end = this.add(
        plate([[-2.18, 0.86], [-2.24, 0.93], [-2.64, 0.97], [-2.66, 0.62], [-2.52, 0.28], [-2.32, 0.28], [-2.3, 0.55]], 0.016),
        "main",
      );
      end.position.z = side * 0.485;
    }
    for (const side of [-1, 1]) {
      this.add(tube([[-2.3, 0.37, side * 0.07], [-2.36, 0.6, side * 0.09], [-2.36, 0.77, side * 0.1]], 0.014), "carbon");
    }
  }

  buildWheels() {
    // Reihenfolge wie im Fahrzeugmodell: vorn links, vorn rechts, hinten links, hinten rechts
    this.wheels = [FRONT, REAR].flatMap(({ x, z, width }) =>
      [-1, 1].map((side) => {
        const hub = new THREE.Group();
        hub.position.set(x, WHEEL_RADIUS, side * z);
        const spin = new THREE.Group();
        hub.add(spin);
        this.group.add(hub);
        const half = width / 2;
        const profile = [
          [0.235, -half], [0.3, -half], [0.342, -half * 0.88], [WHEEL_RADIUS, -half * 0.6], [WHEEL_RADIUS, half * 0.6],
          [0.342, half * 0.88], [0.3, half], [0.235, half],
        ].map(([radius, at]) => new THREE.Vector2(radius, at));
        this.add(new THREE.LatheGeometry(profile, 56), "rubber", spin).rotation.x = Math.PI / 2;
        const face = side * (half + 0.001);
        const cover = this.add(new THREE.CylinderGeometry(0.236, 0.236, width * 0.94, 40), "carbon", spin);
        cover.rotation.x = Math.PI / 2;
        // Zwei Bögen auf der Flanke zeigen Reifenmischung und Drehung.
        for (const start of [0.25, 0.25 + Math.PI]) {
          const arc = this.add(new THREE.TorusGeometry(0.287, 0.011, 6, 40, Math.PI * 0.72), "stripe", spin);
          arc.position.z = face;
          arc.scale.z = 0.35;
          arc.rotation.z = start;
        }
        for (let i = 0; i < 5; i++) {
          const spoke = this.add(new THREE.BoxGeometry(0.17, 0.022, 0.008), "metal", spin);
          const angle = (i / 5) * 2 * Math.PI;
          spoke.position.set(Math.cos(angle) * 0.125, Math.sin(angle) * 0.125, side * width * 0.473);
          spoke.rotation.z = angle;
        }
        const nut = this.add(new THREE.CylinderGeometry(0.035, 0.035, 0.03, 16), "metal", spin);
        nut.rotation.x = Math.PI / 2;
        nut.position.z = side * width * 0.48;
        return { hub, spin, side, front: x > 0, rods: this.buildSuspension(x, side) };
      }),
    );
  }

  /** Querlenker und Druckstrebe: [Punkt an der Karosserie, Punkt am Rad]. */
  buildSuspension(x, side) {
    const inner = x > 0 ? 0.17 : 0.13;
    const outer = (x > 0 ? FRONT.z - FRONT.width / 2 : REAR.z - REAR.width / 2) - 0.02;
    const top = x > 0 ? 0.5 : 0.44;
    return [
      [[x + 0.24, top, inner], [x + 0.02, 0.5, outer]],
      [[x - 0.3, top, inner], [x - 0.02, 0.5, outer]],
      [[x + 0.24, 0.27, inner], [x + 0.02, 0.23, outer]],
      [[x - 0.3, 0.27, inner], [x - 0.02, 0.23, outer]],
      [[x + 0.02, top + 0.03, inner], [x, 0.25, outer]],
    ].map(([body, wheel], i) => {
      const rod = new Rod(this.materials.carbon, i === 4 ? 0.013 : 0.011);
      this.group.add(rod.mesh);
      const place = ([px, py, pz]) => new THREE.Vector3(px, py, pz * side);
      return { rod, body: place(body), wheel: place(wheel) };
    });
  }

  /**
   * travel: Einfederung je Rad in Metern, schon verstärkt; lift: Anheben der Karosserie;
   * steer: Lenkwinkel, links positiv; roll: Drehwinkel der Räder.
   */
  setPose({ travel, lift, steer, roll, drs }) {
    const [fl, fr, rl, rr] = travel;
    const front = (fl + fr) / 2;
    const rear = (rl + rr) / 2;
    const width = FRONT.z + REAR.z;
    this.body.position.y = lift - (front + rear) / 2;
    this.body.rotation.z = -Math.atan((front - rear) / (2 * AXLE)); // vorn tiefer: Nase nach unten
    this.body.rotation.x = Math.atan((fr + rr - fl - rl) / 2 / width); // rechts tiefer: nach rechts geneigt
    this.body.updateMatrix();
    for (const wheel of this.wheels) {
      wheel.hub.rotation.y = wheel.front ? steer : 0;
      wheel.spin.rotation.z = -roll;
      for (const { rod, body, wheel: end } of wheel.rods) rod.span(body.clone().applyMatrix4(this.body.matrix), end);
    }
    this.flap.rotation.z = drs ? -0.06 : -0.62;
  }

  dispose() {
    this.group.traverse((node) => node.geometry?.dispose());
    Object.values(this.materials).forEach((material) => material.dispose());
  }
}
