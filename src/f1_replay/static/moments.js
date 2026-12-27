import { element } from "./format.js";

const names = new Intl.ListFormat("de");
const RUN_UP = 6; // Sekunden Anlauf vor dem Moment
const LEAD = 8; // Sekunden vor der Ziellinie, wenn der Moment kurz dahinter liegt
const SEARCH = 15; // So weit kann die gemeldete Zeit vom Platzwechsel im Replay abweichen

/** Texte zu einem Moment: Runde, Überschrift, Zusatz und ein Hinweis zur Genauigkeit. */
export function describe({ kind, lap, codes, position, reason, turn, outcome, lapFrom }) {
  const [a, b] = codes;
  const round = lapFrom === "estimate" ? `ca. R ${lap}` : `R ${lap}`;
  if (kind === "pass") return { round, title: `${a} an ${b} vorbei`, detail: `auf P${position}`, hint: "" };
  if (kind === "duel") return { round, title: `Duell ${a} gegen ${b}`, detail: `${a} vorn, P${position}`, hint: "" };
  const place = turn ? `, Kurve ${turn}` : "";
  const hint = { estimate: "Runde geschätzt", report: "Runde der Meldung" }[lapFrom] ?? "";
  return { round, title: `${reason}: ${names.format(codes)}${place}`, detail: outcome, hint };
}

/** Beim Laden: Muss die Rennsituation schon vor der Ziellinie beginnen? */
export const leadFor = ({ at }) => (at < RUN_UP + LEAD ? LEAD : 0);

/** Wann soll das Replay einsetzen? */
export function startTime(moment, scene, track) {
  let time = moment.at;
  if (moment.place) {
    const [x, y] = moment.place;
    const away = (i) => Math.hypot(track.x[i] - x, track.y[i] - y);
    const nearest = track.x.reduce((best, _, i) => (away(i) < away(best) ? i : best), 0);
    time = Math.min(...[0, 1].map((k) => scene.timeAt(k, nearest * track.step)));
  } else if (moment.kind !== "incident") {
    // Die Zeitnahme meldet den Wechsel einige Sekunden daneben, das Replay kennt ihn genauer.
    const changes = scene
      .leadChanges()
      .filter(({ t, leader }) => Math.abs(t - time) < SEARCH && (moment.kind === "duel" || leader === 0))
      .sort((p, q) => Math.abs(p.t - time) - Math.abs(q.t - time));
    if (changes.length) time = changes[0].t;
  }
  return time - RUN_UP;
}

/** Ausklappbare Liste der Rennmomente mit Filtern. ``onPick`` bekommt den angeklickten Moment. */
export class MomentList {
  constructor(root, onPick) {
    this.root = root;
    this.onPick = onPick;
    this.list = root.querySelector("ol");
    this.driver = root.querySelector("select");
    this.count = root.querySelector(".count");
    this.all = [];
    this.current = null;
    root.addEventListener("change", () => this.render());
  }

  load(moments, drivers) {
    this.all = moments;
    this.current = null;
    const before = this.driver.value;
    const involved = new Set(moments.flatMap((m) => m.cars));
    const options = drivers.filter((d) => involved.has(d.number)).map((d) => [d.number, `${d.code} ${d.name}`]);
    this.driver.replaceChildren(
      ...[["", "Alle"], ...options].map(([value, text]) => element("option", { value }, text)),
    );
    this.driver.value = options.some(([v]) => String(v) === before) ? before : "";
    this.render();
  }

  wait() {
    this.list.replaceChildren();
    this.count.textContent = "Lädt …";
  }

  get shown() {
    const kind = this.root.querySelector('[name="moment-kind"]:checked').value;
    const driver = this.driver.value;
    return this.all.filter(
      (m) => (!kind || (m.kind === "incident") === (kind === "incident")) && (!driver || m.cars.includes(Number(driver))),
    );
  }

  get playable() {
    return this.shown.filter((m) => m.at !== null);
  }

  /** Der nächste (1) oder vorige (-1) abspielbare Moment im gewählten Filter. */
  neighbour(direction) {
    const order = this.all.indexOf(this.current);
    const others = this.playable.filter((m) => Math.sign(this.all.indexOf(m) - order) === direction);
    return others.at(direction > 0 ? 0 : -1);
  }

  mark(moment) {
    this.current = moment;
    for (const row of this.list.children) {
      row.firstChild.toggleAttribute("aria-current", row.moment === moment);
    }
  }

  render() {
    const { shown, playable } = this;
    this.count.textContent = shown.length ? `${shown.length} ${shown.length === 1 ? "Moment" : "Momente"}, ${playable.length} mit Replay` : "";
    if (!shown.length) {
      this.list.replaceChildren(element("li", { className: "empty" }, "Keine Momente gefunden."));
      return;
    }
    this.list.replaceChildren(
      ...shown.map((moment) => {
        const { round, title, detail, hint } = describe(moment);
        const parts = [
          element("span", { className: "round" }, round),
          element("span", { className: "what" }, title, element("small", {}, [detail, hint].filter(Boolean).join(" · "))),
        ];
        const row =
          moment.at === null
            ? element("div", { className: "moment", title: "Ohne Replay: Es fehlt ein zweites Auto oder der genaue Zeitpunkt." }, ...parts)
            : element("button", { type: "button", className: "moment", onclick: () => this.onPick(moment) }, ...parts);
        const item = element("li", {}, row);
        item.moment = moment;
        return item;
      }),
    );
    this.mark(this.current);
  }
}
