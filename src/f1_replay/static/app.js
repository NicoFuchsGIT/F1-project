import { Attitude } from "./attitude.js";
import { Charts } from "./charts.js";
import { clock, element, lapTime, metres, seconds, signed, tyre } from "./format.js";
import { GMeter } from "./gmeter.js";
import { TrackMap } from "./map.js";
import { MomentList, describe, leadFor, startTime } from "./moments.js";
import { ResultTable, liveryChip } from "./results.js";
import { Scene } from "./scene.js";
import { onThemeChange, setLiveries, teamColors } from "./theme.js";

const $ = (id) => document.getElementById(id);
const PLAY = "M7 4l13 8-13 8z";
const PAUSE = "M6 4h4v16H6zM14 4h4v16h-4z";

const KINDS = { race: "Rennen", qualifying: "Qualifying", sprint: "Sprint", "sprint-qualifying": "Sprint-Qualifying" };
const NO_LAPS = "Für diese Session hat OpenF1 keine Rundendaten.";

const state = { weekends: new Map(), session: null, drivers: [], replay: null, scenes: {}, mode: "ghost", view: "map", t: 0, playing: false, speed: 1 };
const map = new TrackMap($("map"));
const charts = new Charts($("charts"), (distance) => seek(scene().timeAt(0, distance)));
const gMeter = new GMeter($("g-meter"));
const attitude = new Attitude($("attitude"));
const moments = new MomentList($("moments"), playMoment);
const results = new ResultTable($("results"), comparePair);
const cockpits = [...document.querySelectorAll(".cockpit")];
const scene = () => state.scenes[state.mode];
// 3D-Ansichten werden erst beim ersten Umschalten geladen.
const stages = {
  track: { load: () => import("./track3d.js").then(({ TrackView }) => TrackView) },
  bench: { load: () => import("./bench3d.js").then(({ Bench }) => Bench) },
};

// -- Laden ----------------------------------------------------------------------------

async function api(path) {
  let response;
  try {
    response = await fetch(`api/${path}`);
  } catch {
    throw new Error("Die App antwortet nicht. Läuft f1-replay im Terminal noch?");
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = typeof body?.detail === "string" ? body.detail : `Unerwarteter Fehler ${response.status}.`;
    throw new Error(detail);
  }
  return body;
}

function say(text) {
  $("message").textContent = text ?? "";
  $("message").hidden = !text;
}

/** Führt ``task`` aus und zeigt Fehler an. Ein neuerer Aufruf macht ältere wirkungslos. */
let latest = 0;
async function busy(label, task) {
  const ticket = ++latest;
  const current = () => ticket === latest;
  say(null);
  $("load").disabled = $("list-toggle").disabled = true;
  $("load").textContent = label;
  try {
    await task(current);
  } catch (error) {
    if (current()) say(error.message);
    if (!(error instanceof Error) || error.name === "TypeError") console.error(error);
  } finally {
    if (current()) {
      $("load").disabled = false;
      $("list-toggle").disabled = !state.drivers.length;
      $("load").textContent = "Vergleichen";
      $("stage").classList.remove("loading");
    }
  }
}

function fill(select, options, value) {
  select.replaceChildren(...options.map(([v, text]) => element("option", { value: v }, text)));
  if (options.some(([v]) => String(v) === String(value))) select.value = value;
}

/** Lädt die Wochenenden einer Saison. ``wanted`` ist die gewünschte Session. */
async function loadSeason(current, wanted) {
  const sessions = await api(`sessions?year=${$("year").value}`);
  if (!current()) return;
  state.weekends = new Map();
  for (const session of sessions) {
    if (!state.weekends.has(session.weekend)) state.weekends.set(session.weekend, []);
    state.weekends.get(session.weekend).push(session);
  }
  const chosen = sessions.find((s) => s.id === wanted);
  const weekends = [...state.weekends].reverse(); // das neueste zuerst
  fill($("race"), weekends.map(([key, [first]]) => [key, first.name]), chosen?.weekend);
  if (!sessions.length) {
    state.drivers = [];
    throw new Error("In dieser Saison ist noch nichts gefahren.");
  }
  fillSessions(chosen?.kind);
}

/** Sessions des gewählten Wochenendes, möglichst wieder dieselbe Art. */
function fillSessions(kind = state.session?.kind) {
  const sessions = state.weekends.get($("race").value);
  const options = Object.keys(KINDS)
    .map((k) => sessions.find((s) => s.kind === k))
    .filter(Boolean);
  fill($("session"), options.map((s) => [s.id, KINDS[s.kind]]), options.find((s) => s.kind === kind)?.id);
  chooseSession();
}

function chooseSession() {
  state.session = state.weekends.get($("race").value).find((s) => s.id === $("session").value);
  // Im Qualifying fährt jeder für sich: kein gemeinsames Rennen, dafür ein Ergebnis.
  $("linked-field").hidden = qualifying();
  $("list-toggle").textContent = qualifying() ? "Ergebnis" : "Rennmomente";
}

const qualifying = () => state.session?.kind.endsWith("qualifying") ?? false;
const phaseName = (phase) => `${state.session.kind === "qualifying" ? "Q" : "SQ"}${phase}`;
const chosenDriver = (k) => state.drivers.find((d) => String(d.number) === $(`driver${k}`).value);

async function loadDrivers(current, wanted) {
  const drivers = await api(`sessions/${state.session.id}/drivers`);
  if (!current()) return;
  state.drivers = drivers;
  const options = drivers.map((d) => [d.number, `${d.code} ${d.name}`]);
  fill($("driver0"), options, wanted?.a ?? drivers[0]?.number);
  fill($("driver1"), options, wanted?.b ?? drivers[1]?.number);
  $("linked").checked = !qualifying() && (!wanted || wanted.lapA === wanted.lapB);
  const lap = drivers.length && !qualifying() && fastestLap(drivers[0]);
  fillLaps(0, wanted?.lapA ?? (lap || bestLap(0)));
  fillLaps(1, wanted?.lapB ?? (lap || bestLap(1)));
  colorPicker();
  if (!drivers.length) throw new Error(NO_LAPS);
}

/** Schnellste freie Rennrunde. */
function fastestLap({ laps }) {
  const flying = laps.filter((l) => l.number > 1 && !l.pitIn && !l.pitOut);
  return (flying.length ? flying : laps).reduce((x, y) => (y.time < x.time ? y : x)).number;
}

/** Bestzeit im Qualifying: im gewünschten Abschnitt, sonst im letzten erreichten. */
function bestLap(k, phase) {
  const best = chosenDriver(k)?.best ?? [];
  return (best[phase - 1] ?? best.findLast((b) => b))?.lap;
}

function fillLaps(k, wanted) {
  const options = (chosenDriver(k)?.laps ?? []).map((lap) => {
    const name = lap.phase ? phaseName(lap.phase) : lap.number;
    const notes = [lapTime(lap.time), tyre(lap.compound), (lap.pitIn || lap.pitOut) && "Box", lap.deleted && "gestrichen"];
    return [lap.number, [name, ...notes].filter(Boolean).join(" · ")];
  });
  fill($(`lap${k}`), options, wanted);
}

/** Die Striche neben A und B zeigen schon bei der Auswahl die Farben, die gleich gelten. */
function colorPicker() {
  const drivers = [0, 1].map(chosenDriver);
  const colors = drivers.every(Boolean) ? teamColors(drivers.map((d) => d.livery)).colors : [];
  document.querySelectorAll(".side").forEach((side, k) => side.style.setProperty("--car", colors[k] ?? ""));
}
onThemeChange(colorPicker);

/** Lädt die gewählten Runden. Mit ``moment`` springt das Replay dorthin und spielt ab. */
async function loadReplay(current, moment = null) {
  const [a, lapA, b, lapB] = ["driver0", "lap0", "driver1", "lap1"].map((id) => $(id).value);
  if (!state.drivers.length) throw new Error(NO_LAPS);
  const { id: session, name, year, kind } = state.session;
  const title = `${name} ${year}${kind === "race" ? "" : `, ${KINDS[kind]}`}`;
  $("stage").classList.add("loading");
  const replay = await api(`replay?session=${session}&a=${a}&lap_a=${lapA}&b=${b}&lap_b=${lapB}${moment ? `&lead=${leadFor(moment)}` : ""}`);
  if (!current()) return;
  const query = new URLSearchParams({ year, race: session, a, lapA, b, lapB });
  history.replaceState(null, "", `?${query}`);
  if (moment && replay.race) state.mode = "race";
  show(replay, title);
  showMoment(moment);
  if (!moment) return;
  seek(startTime(moment, scene(), replay.track));
  setPlaying(true);
  // Auf schmalen Schirmen liegt das Bild sonst unter der Auswahl.
  if (matchMedia("(max-width: 1050px)").matches) $("stage").scrollIntoView({ behavior: "smooth" });
}

// -- Liste: Rennmomente oder Ergebnis -----------------------------------------------------

let listed = null; // Session, deren Liste geladen ist

async function openList(open) {
  $("results").hidden = !open || !qualifying();
  $("moments").hidden = !open || qualifying();
  $("list-toggle").setAttribute("aria-expanded", open);
  const { id } = state.session ?? {};
  if (!open || listed === id) return;
  if (qualifying()) {
    results.load(state.drivers, [1, 2, 3].map(phaseName));
    listed = id;
    return;
  }
  moments.wait();
  await busy("Lädt …", async (current) => {
    const found = await api(`sessions/${id}/moments`);
    if (!current()) return;
    moments.load(found, state.drivers);
    listed = id;
  });
  if (listed !== id) openList(false); // Fehler, die Meldung steht oben
}

/** Eine andere Session ist gewählt: Die alte Liste passt nicht mehr. */
function forgetList() {
  listed = null;
  openList(false);
  showMoment(null);
}

/** Zwei Zeiten aus dem Ergebnis vergleichen. */
function comparePair(pair) {
  setPlaying(false);
  openList(false);
  pair.forEach(({ driver, lap }, k) => {
    $(`driver${k}`).value = driver;
    fillLaps(k, lap);
  });
  colorPicker();
  busy("Lädt …", loadReplay);
}

function playMoment(moment) {
  setPlaying(false);
  openList(false);
  moments.mark(moment);
  moment.cars.forEach((number, k) => {
    $(`driver${k}`).value = number;
    fillLaps(k, moment.lap);
  });
  colorPicker();
  $("linked").checked = true;
  busy("Lädt …", (current) => loadReplay(current, moment));
}

function showMoment(moment) {
  moments.mark(moment);
  $("moment-bar").hidden = !moment;
  if (!moment) return;
  const { round, title, detail, hint } = describe(moment);
  $("moment-title").textContent = title;
  $("moment-detail").textContent = [round, detail, hint].filter(Boolean).join(" · ");
  updateNeighbours();
}

function updateNeighbours() {
  $("moment-previous").disabled = !moments.neighbour(-1);
  $("moment-next").disabled = !moments.neighbour(1);
}

// -- Anzeigen ---------------------------------------------------------------------------

function show(replay, title) {
  state.replay = replay;
  state.scenes = { ghost: new Scene(replay.ghost), race: replay.race && new Scene(replay.race) };
  const { cars } = replay;
  // Dieselbe Person mit zwei Runden: Das Kürzel allein wäre mehrdeutig.
  const same = cars[0].code === cars[1].code;
  const phases = cars.map((car) => car.phase && phaseName(car.phase));
  const twoPhases = phases[0] !== phases[1];
  cars.forEach((car, k) => {
    car.phaseName = phases[k];
    car.short = !same ? car.code : twoPhases ? phases[k] : `R${car.lap}`;
    if (same) car.code += ` ${car.short}`;
  });

  const laps = cars[0].lap === cars[1].lap ? `Runde ${cars[0].lap}` : `Runde ${cars[0].lap} gegen ${cars[1].lap}`;
  $("title").textContent = `${title}, ${phases[0] ? (twoPhases ? phases.join(" gegen ") : phases[0]) : laps}`;
  setLiveries(cars.map((car) => car.livery));
  document.title = `${cars[0].code} gegen ${cars[1].code} · F1 Replay`;
  cars.forEach((car, k) => {
    document.querySelectorAll(`[data-code="${k}"]`).forEach((node) => (node.textContent = car.code));
    buildCockpit(cockpits[k], car);
    $(`g-code${k}`).textContent = car.short;
    for (const [kind, value] of Object.entries(car.peakG)) $(`g-${kind}${k}`).textContent = `${seconds(value, 1)} g`;
  });
  attitude.load(cars);
  buildTables(replay);

  const raceInput = document.querySelector('[name="mode"][value="race"]');
  raceInput.disabled = !replay.race;
  $("modes").hidden = Boolean(phases[0]);
  $("race-mode").title = replay.race ? "" : "Nur wenn zwei Fahrer dieselbe Runde zeigen";
  if (!replay.race) state.mode = "ghost";
  document.querySelector(`[name="mode"][value="${state.mode}"]`).checked = true;

  $("stage").hidden = false;
  map.load(replay.track, replay.segments, cars);
  $("map").setAttribute("aria-label", `Strecke mit ${cars[0].name} und ${cars[1].name}`);
  charts.load(replay.charts, replay.track, cars);
  // Nur die eigene Runde: Im Ghost-Duell fährt das schnellere Auto danach noch weiter.
  gMeter.load(
    state.scenes.ghost.cars.map(({ gLat, gLong }, k) =>
      gLat.map((lateral, i) => [lateral, gLong[i]]).slice(0, Math.ceil(cars[k].lapTime / replay.ghost.step)),
    ),
  );
  stage()?.load(replay, Object.values(state.scenes).filter(Boolean));
  startScene(0);
}

/** Die sichtbare 3D-Ansicht; auf der Karte keine. */
function stage() {
  return stages[state.view]?.stage;
}

/** Wechselt die Ansicht. In 3D bleibt die Karte klein in der Ecke. */
async function setView(view) {
  state.view = view;
  const entry = stages[view];
  if (entry) {
    try {
      const View = await entry.load();
      if (state.view !== view) return; // inzwischen weitergeklickt
      entry.stage ??= new View($(`view-${view}`));
      if (state.replay && entry.stage.replay !== state.replay) {
        entry.stage.load(state.replay, Object.values(state.scenes).filter(Boolean));
      }
    } catch (error) {
      console.error(error);
      say("Die 3D-Ansicht startet nicht. Sie braucht WebGL, das im Browser abgeschaltet sein kann.");
      document.querySelector('[name="view"][value="map"]').checked = true;
      return setView("map");
    }
  }
  for (const name of Object.keys(stages)) $(`view-${name}`).hidden = name !== view;
  for (const caption of document.querySelectorAll(".caption[data-view]")) caption.hidden = caption.dataset.view !== view;
  $("map").classList.toggle("inset", Boolean(entry));
  map.setCamera(entry ? "mini" : document.querySelector('[name="camera"]:checked').value);
  if (!state.playing) render(0);
}

function startScene(t) {
  $("seek").min = scene().start;
  $("seek").max = scene().duration;
  seek(t);
}

function buildCockpit(root, car) {
  const tyres = tyre(car.compound);
  const meter = (label) => {
    const bar = element("i");
    return [element("div", { className: "meter" }, label, element("div", {}, bar)), bar];
  };
  const [gas, gasBar] = meter("Gas");
  const [brake, brakeBar] = meter("Bremse");
  const speed = element("b");
  const gear = element("b");
  root.replaceChildren(
    element("h2", { title: car.name }, car.name),
    element("div", { className: "team" }, liveryChip(car.livery), car.team),
    element(
      "div",
      { className: "lap-info", title: car.deleted ? "Diese Zeit wurde gestrichen." : "" },
      [car.phaseName, lapTime(car.lapTime), car.deleted && "gestrichen", tyres && (car.tyreAge ? `${tyres}, ${car.tyreAge} R.` : tyres)].filter(Boolean).join(" · "),
    ),
    element(
      "div",
      { className: "now" },
      speed,
      element("span", {}, "km/h"),
      element("span", { className: "gear" }, "Gang", gear),
    ),
    gas,
    brake,
  );
  root.parts = { speed, gear, gasBar, brakeBar };
}

function buildTables({ cars, segments }) {
  const table = (first, rows) =>
    element(
      "table",
      {},
      element(
        "thead",
        {},
        element("tr", {}, ...[first, cars[0].code, cars[1].code, "Differenz"].map((h) => element("th", { scope: "col" }, h))),
      ),
      element(
        "tbody",
        {},
        ...rows.map(([name, a, b, format]) =>
          element(
            "tr",
            {},
            element("th", { scope: "row" }, name),
            element("td", {}, a == null ? "–" : format(a)),
            element("td", {}, b == null ? "–" : format(b)),
            element("td", {}, a == null || b == null ? "–" : signed(b - a)),
          ),
        ),
      ),
    );
  $("tables").replaceChildren(
    table("Offizielle Zeiten", [
      ...[0, 1, 2].map((i) => [`Sektor ${i + 1}`, cars[0].sectors[i], cars[1].sectors[i], seconds]),
      ["Runde", cars[0].lapTime, cars[1].lapTime, lapTime],
    ]),
    table(
      "Abschnitt (berechnet)",
      segments.map((s) => [`${metres(s.from)} – ${metres(s.to)}`, ...s.times, seconds]),
    ),
  );
}

function render(elapsed) {
  const now = [scene().car(0, state.t), scene().car(1, state.t)];
  map.draw(now, elapsed);
  charts.setProgress(now.map((car) => car.progress));
  gMeter.draw(scene(), state.t);
  attitude.draw(now);
  stage()?.draw(scene(), state.t, state.speed);
  now.forEach((car, k) => {
    const { speed, gear, gasBar, brakeBar } = cockpits[k].parts;
    speed.textContent = Math.round(car.speed);
    gear.textContent = car.gear || "N";
    gasBar.style.width = `${car.throttle}%`;
    brakeBar.style.width = car.brake ? "100%" : "0";
    $(`g-now${k}`).textContent = `${seconds(Math.hypot(car.gLat, car.gLong), 1)} g`;
  });
  const gap = Math.round(scene().gapAt(state.t) * 1000) / 1000;
  const codes = state.replay.cars.map((car) => car.code);
  $("gap-value").textContent = `${seconds(Math.abs(gap))} s`;
  $("gap-text").textContent = gap === 0 ? "gleichauf" : `${codes[gap > 0 ? 0 : 1]} vor ${codes[gap > 0 ? 1 : 0]}`;
  $("clock").textContent = clock(state.t);
  $("seek").value = state.t;
  $("seek").setAttribute("aria-valuetext", clock(state.t));
}

// -- Abspielen --------------------------------------------------------------------------

let previous = null;
function tick(timestamp) {
  if (!state.playing) return;
  const elapsed = Math.min((timestamp - (previous ?? timestamp)) / 1000, 0.1);
  previous = timestamp;
  state.t = Math.min(state.t + elapsed * state.speed, scene().duration);
  render(elapsed);
  if (state.t >= scene().duration) setPlaying(false);
  else requestAnimationFrame(tick);
}

function setPlaying(playing) {
  if (playing === state.playing) return;
  state.playing = playing;
  $("play-icon").setAttribute("d", playing ? PAUSE : PLAY);
  $("play").setAttribute("aria-label", playing ? "Pause" : "Abspielen");
  if (playing) {
    if (state.t >= scene().duration) state.t = scene().start;
    previous = null;
    requestAnimationFrame(tick);
  }
}

function seek(t) {
  state.t = Math.min(Math.max(t, scene().start), scene().duration);
  render(0);
}

$("play").addEventListener("click", () => setPlaying(!state.playing));
$("seek").addEventListener("input", (event) => seek(Number(event.target.value)));

for (const input of document.querySelectorAll(".map-panel [type=radio]")) {
  input.addEventListener("change", () => {
    if (input.name === "speed") state.speed = Number(input.value);
    if (input.name === "camera") {
      map.setCamera(input.value);
      if (!state.playing) glide();
    }
    if (input.name === "view") setView(input.value);
    if (input.name === "travel" || input.name === "lean") stage().setExaggeration(Number(input.value));
    if (input.name === "shot") stage().setCamera({ shot: input.value });
    if (input.name === "follow") stage().setCamera({ follow: Number(input.value) });
    if (input.name === "mode") {
      // An derselben Stelle der Strecke bleiben, nicht zur selben Uhrzeit.
      const { progress } = scene().car(0, state.t);
      const begun = state.t > 0;
      state.mode = input.value;
      startScene(begun ? scene().timeAt(0, progress) : 0);
    }
  });
}

/** Kamerafahrt im Pausenzustand. */
function glide() {
  let last = performance.now();
  const end = last + 900;
  const step = (now) => {
    if (state.playing) return;
    render(Math.max((now - last) / 1000, 0.001));
    last = now;
    if (now < end) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

document.addEventListener("keydown", (event) => {
  if (!state.replay || event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.target.closest("select, button, summary, input")) return;
  const jump = event.shiftKey ? 5 : 1;
  if (event.key === " ") setPlaying(!state.playing);
  else if (event.key === "ArrowLeft") seek(state.t - jump);
  else if (event.key === "ArrowRight") seek(state.t + jump);
  else return;
  event.preventDefault();
});

// -- Auswahl ------------------------------------------------------------------------------

$("year").addEventListener("change", () => {
  forgetList();
  busy("Lädt …", async (current) => {
    await loadSeason(current);
    if (current()) await loadDrivers(current);
  });
});
$("race").addEventListener("change", () => {
  forgetList();
  fillSessions();
  busy("Lädt …", (current) => loadDrivers(current));
});
$("session").addEventListener("change", () => {
  forgetList();
  chooseSession();
  busy("Lädt …", (current) => loadDrivers(current));
});
$("list-toggle").addEventListener("click", () =>
  openList($("list-toggle").getAttribute("aria-expanded") !== "true"),
);
$("moments").addEventListener("change", updateNeighbours);
$("moment-previous").addEventListener("click", () => playMoment(moments.neighbour(-1)));
$("moment-next").addEventListener("click", () => playMoment(moments.neighbour(1)));

for (const k of [0, 1]) {
  $(`driver${k}`).addEventListener("change", () => {
    colorPicker();
    if (qualifying()) {
      // Im selben Abschnitt vergleichen, sofern beide dort gefahren sind.
      const other = chosenDriver(1 - k).laps.find((lap) => String(lap.number) === $(`lap${1 - k}`).value);
      return fillLaps(k, bestLap(k, other?.phase));
    }
    const before = Number($(`lap${k}`).value);
    fillLaps(k, before);
    if (Number($(`lap${k}`).value) === before) return;
    // Ausgeschieden oder Runde unterbrochen: die nächstgelegene Runde nehmen.
    const laps = [...$(`lap${k}`).options].map((o) => Number(o.value));
    $(`lap${k}`).value = laps.reduce((x, y) => (Math.abs(y - before) < Math.abs(x - before) ? y : x));
    if ($("linked").checked) follow(k);
  });
  $(`lap${k}`).addEventListener("change", () => $("linked").checked && follow(k));
}
$("linked").addEventListener("change", () => $("linked").checked && follow(0));

function follow(k) {
  const lap = $(`lap${k}`).value;
  const other = $(`lap${1 - k}`);
  if ([...other.options].some((o) => o.value === lap)) return void (other.value = lap);
  const name = $(`driver${1 - k}`).selectedOptions[0]?.textContent;
  say(`${name} hat keine vollständige Runde ${lap}.`);
}

$("picker").addEventListener("submit", (event) => {
  event.preventDefault();
  setPlaying(false);
  openList(false);
  busy("Lädt …", loadReplay);
});

// -- Start ----------------------------------------------------------------------------------

busy("Lädt …", async (current) => {
  const url = Object.fromEntries(new URLSearchParams(location.search));
  const wanted = url.race && url.a && url.lapA && url.b && url.lapB ? url : null;
  const years = await api("seasons");
  fill($("year"), years.map((y) => [y, y]), wanted?.year);
  try {
    await loadSeason(current, wanted?.race);
  } catch (error) {
    // Vor dem ersten Rennen des Jahres ist die laufende Saison leer.
    if (wanted || years.length < 2) throw error;
    $("year").value = years[1];
    await loadSeason(current);
  }
  await loadDrivers(current, wanted);
  if (current()) await loadReplay(current);
});
