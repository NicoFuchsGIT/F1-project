import { element, lapTime } from "./format.js";

const COLUMNS = 2; // Tabellen nebeneinander, darunter stapelt sie das Stylesheet

/** Ergebnis eines Qualifyings. Nach zwei angeklickten Zeiten ruft es ``onPair`` mit beiden auf. */
export class ResultTable {
  constructor(root, onPair) {
    this.root = root;
    this.onPair = onPair;
    this.tables = root.querySelector(".result-tables");
    this.hint = root.querySelector(".hint");
    this.first = null;
  }

  /** ``phases``: Überschriften der drei Abschnitte, etwa Q1 bis Q3. */
  load(drivers, phases) {
    this.first = null;
    const half = Math.ceil(drivers.length / COLUMNS);
    this.tables.replaceChildren(
      ...[drivers.slice(0, half), drivers.slice(half)].map((rows) => this.buildTable(rows, phases)),
    );
    this.showHint();
  }

  buildTable(drivers, phases) {
    const head = ["Platz", "Fahrer", ...phases].map((text) => element("th", { scope: "col" }, text));
    const rows = drivers.map((driver) =>
      element(
        "tr",
        {},
        element("td", {}, driver.position ?? "–"),
        element("th", { scope: "row", title: `${driver.name}, ${driver.team}` }, liveryChip(driver.livery), driver.code, element("span", {}, driver.name)),
        ...driver.best.map((best, i) => element("td", {}, best ? this.buildTime(driver, best, phases[i]) : "")),
      ),
    );
    return element("table", {}, element("thead", {}, element("tr", {}, ...head)), element("tbody", {}, ...rows));
  }

  buildTime(driver, { time, lap }, phase) {
    if (lap === null) return element("span", { title: "Diese Runde fehlt in den Daten." }, lapTime(time));
    const button = element("button", { type: "button", "aria-pressed": "false" }, lapTime(time));
    button.setAttribute("aria-label", `${driver.name}, ${phase}, ${lapTime(time)}`);
    button.addEventListener("click", () => this.pick({ driver, lap, phase, time, button }));
    return button;
  }

  pick(choice) {
    const { first } = this;
    if (first && first.button !== choice.button) {
      this.clear();
      return this.onPair([first, choice].map(({ driver, lap }) => ({ driver: driver.number, lap })));
    }
    if (first) return this.clear();
    this.first = choice;
    choice.button.setAttribute("aria-pressed", "true");
    this.showHint();
  }

  clear() {
    this.first?.button.setAttribute("aria-pressed", "false");
    this.first = null;
    this.showHint();
  }

  showHint() {
    const { first } = this;
    this.hint.textContent = first
      ? `A: ${first.driver.code}, ${first.phase}, ${lapTime(first.time)}. Jetzt die Zeit für B anklicken.`
      : "Zwei Zeiten anklicken, dann startet der Vergleich.";
  }
}

/** Kleines Feld in den Farben des Autos. */
export function liveryChip({ main, second }) {
  const chip = element("i", { className: "chip" });
  chip.style.background = `linear-gradient(90deg, ${main} 60%, ${second} 60%)`;
  return chip;
}
