# F1 Replay

Zwei Formel-1-Autos in einer Runde vergleichen, aus Rennen, Sprint oder Qualifying, animiert aus der
Vogelperspektive oder in 3D.

- **Ghost-Duell:** Beide starten gleichzeitig an der Ziellinie. Man sieht, wo wer Zeit gewinnt.
- **Rennsituation:** Beide fahren mit dem echten Abstand aus dem Rennen.
- **Rennmomente:** Liste der Überholmanöver, Vorfälle und Strafen eines Rennens oder Sprints. Ein Klick
  spielt die Stelle ab, sechs Sekunden vorher geht es los.
- **Qualifying:** Ergebnis mit den Bestzeiten aus Q1, Q2 und Q3, auch für das Sprint-Qualifying. Zwei
  Zeiten anklicken, und beide Runden laufen als Ghost-Duell.
- **Teamfarben:** Autos, Schilder, Strecke und Diagramme tragen die Farben der Teams. Sind sich zwei zu
  ähnlich, etwa bei Teamkollegen, wird Auto B heller oder dunkler.
- **Karte:** die ganze Strecke oder eine Nahansicht, die einem Auto folgt.
- **3D-Strecke:** die Runde auf der echten Strecke mit ihren Höhen, aus der Verfolgerkamera oder von
  TV-Kameras am Rand.
- **3D-Vergleich:** beide Autos nebeneinander, mit simulierter Federung, Radlast und Abtrieb.
- **g-Kräfte:** Bremsen, Beschleunigen und Kurven als Punkt im Kreis, dazu die Höchstwerte der Runde.
- **Kurvenlage:** beide Autos von hinten, mit Neigung und Last auf der linken und rechten Seite. In der
  3D-Strecke neigen sich die Autos mit, wahlweise echt oder 5- und 10-fach verstärkt.
- **Überhöhte Kurven:** In Zandvoort, Madrid, Dschidda und Abu Dhabi steht die Straße dort schräg, wo sie
  es in echt tut.
- **Werte:** Abstand, Speed, Gang, Gas und Bremse live, dazu Diagramme über die Runde. Die Strecke
  ist in der Farbe des Autos eingefärbt, das im jeweiligen Abschnitt schneller war.

Verglichen werden zwei Fahrer in derselben Runde, in verschiedenen Runden oder ein Fahrer mit sich
selbst (dann nur als Ghost-Duell).

## Starten

Voraussetzung ist Python 3.10 oder neuer. Die Zeilen einzeln ausführen.

Windows (PowerShell):

```powershell
git clone https://github.com/NicoFuchsGIT/F1-project.git
cd F1-project
py -m venv .venv
.\.venv\Scripts\python -m pip install -e .
.\.venv\Scripts\f1-replay
```

macOS und Linux:

```bash
git clone https://github.com/NicoFuchsGIT/F1-project.git
cd F1-project
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/f1-replay
```

Neue Versionen holt danach ein einfaches `git pull`.

Der Browser öffnet sich von selbst auf <http://127.0.0.1:8000>. Ein anderer Port geht mit
`f1-replay --port 8080`.

Tasten: Leertaste spielt ab und pausiert, die Pfeiltasten springen eine Sekunde, mit Umschalt fünf.
Ein Klick in ein Diagramm springt an diese Stelle der Strecke.

## Daten

Die Daten kommen von [OpenF1](https://openf1.org), ohne Konto und ab der Saison 2023. Geladene Runden
liegen in `~/.cache/f1-replay` (änderbar über `F1_REPLAY_CACHE`) und öffnen sich danach sofort.
Während einer laufenden F1-Session sperrt OpenF1 den freien Zugriff. Wo welche Kurve liegt, kommt von
[MultiViewer](https://multiviewer.app). Fehlt eine Strecke dort, geht alles bis auf die Schätzung von
Vorfällen.

Einzelne Sessions haben bei OpenF1 Lücken und lassen sich nicht abspielen, etwa das Qualifying in Baku
2025 und das Rennen in Monaco 2026.

Wie genau ist das?

- **An der Ziellinie exakt.** Der Abstand ist dort auf die offiziellen Rundenzeiten geeicht, an den
  Sektorgrenzen auf die offiziellen Sektorzeiten, sofern diese in sich stimmig sind.
- **Dazwischen auf etwa 0,1 s.** Positionen gibt es nur rund viermal pro Sekunde.
- **Im Qualifying zählt das offizielle Ergebnis.** Die Liste enthält schnelle Runden bis 10 % über der
  eigenen Bestzeit des Abschnitts, gestrichene sind markiert. In 27 geprüften Qualifyings fand sich jede
  offizielle Bestzeit in den Daten wieder. Die Startzeit einer einzelnen Runde ist nur auf 0,2 s genau,
  die App stellt sie nach den Positionen. Bremspunkte liegen danach noch etwa 4 m auseinander, ohne dass
  es am Fahrer liegt.
- **Seitlich gar nicht.** Die Quelle kennt nur die Position entlang der Strecke. Ideallinien oder wer
  innen fährt, lässt sich nicht ablesen. Links und rechts im Bild ist symbolisch.
- **g-Kräfte sind berechnet, nicht gemessen.** Bremsen und Beschleunigen folgen aus dem Speed. Für die
  Kurvenkraft wird eine Fahrlinie geschätzt, die bis zu 4,5 m von der Streckenmitte abweicht. Sie ist
  für beide Autos gleich, Unterschiede kommen also nur vom Tempo. Kurze Spitzen fallen durch die
  Glättung kleiner aus, Bodenwellen fehlen, und bei Funklücken sind einzelne Ausreißer möglich.
- **Überhöhte Kurven sind nachgeschlagen.** In den Daten steht die Schräge nicht. Eingebaut sind nur
  Kurven mit veröffentlichtem Winkel: Zandvoort 3 (19°) und 14 (18°), Madrid 12 (13,5°), Dschidda 13
  (12°) und Abu Dhabi 9 (5°). Weitere lassen sich in `banking.py` ergänzen. Wo die Schräge beginnt und
  endet, ist angenommen, ebenso dass sie über die ganze Breite gleich ist. Die g-Kräfte gelten dort quer
  zum Auto, also das, was der Fahrer spürt. Eine Gegenprobe stützt die Winkel: Als flache Kurve müssten
  die Reifen in Zandvoort 3 mit dem Dreifachen ihrer Last haften, in den übrigen Kurven dort höchstens
  mit dem 2,2-Fachen. Mit 19° ist es das 1,4-Fache.
- **Rennmomente sind gefiltert.** Platzwechsel zählen nur auf der Strecke und nur, wenn die Rundenzeiten
  sie bestätigen. Boxenstopps, Autos mit einem Problem (über 5 s langsamer als das Feld) und die ersten
  25 s nach dem Start fallen weg. Vorfälle meldet die Rennleitung erst Minuten später. Seit Mitte 2026
  nennt sie die Uhrzeit, davor schätzt die App die Runde und schreibt „ca.“ dazu. In einer Prüfung an 28
  Vorfällen war die Runde 20-mal eindeutig, davon 16-mal richtig. Die übrigen zeigt sie ohne Replay.
- **Die Lackierungen sind angelehnt, nicht nachgebaut.** Farben ohne Logos und Sponsoren, von Hand in
  `liveries.py` festgelegt und so gewählt, dass sich die Teams unterscheiden. Sondermodelle fehlen.
- **Die 3D-Strecke ist nur so genau wie die Daten.** Verlauf und Höhen sind echt: Zwei Fahrer weichen in
  der Höhe meist nur wenige Zentimeter voneinander ab, und die Brücke in Suzuka entsteht von selbst.
  Die Fahrlinie ist geschätzt und für beide gleich. Fahren die Autos dicht beieinander, rückt die App
  sie nebeneinander, wer wirklich innen war, weiß sie nicht. Breite (12 m), Randsteine und Wiese sind
  angenommen, Gebäude fehlen.
- **Kurvenlage und 3D-Vergleich sind simuliert.** Federwege, Radlasten und Abtrieb kennt nur das Team.
  Das Modell in `vehicle.py` leitet sie aus Speed und g-Kräften ab, mit angenommenen Kennwerten, die
  für alle Autos und Strecken gleich sind. Es zeigt, wie ein typisches Auto reagiert, nicht welches
  Team das bessere Fahrwerk hat. Echt sind Speed, Reifenmischung und bis 2025 das DRS. Für die
  beweglichen Flügel ab 2026 liefert die Quelle keine Daten, der Abtrieb auf Geraden ist dort eher zu
  hoch.

## Aufbau

| Datei | Aufgabe |
|---|---|
| `src/f1_replay/sources/base.py` | Schnittstelle, die jede Datenquelle erfüllen muss |
| `src/f1_replay/sources/openf1.py` | OpenF1 abrufen und zwischenspeichern |
| `src/f1_replay/replay.py` | Strecke, Fahrtverlauf und Abstände berechnen |
| `src/f1_replay/banking.py` | Überhöhte Kurven: Winkel, Lage und Wirkung auf die Kräfte |
| `src/f1_replay/moments.py` | Überholmanöver, Vorfälle und Strafen finden |
| `src/f1_replay/qualifying.py` | Runden nach Q1 bis Q3 ordnen, Bestzeiten, gestrichene Zeiten |
| `src/f1_replay/liveries.py` | Farben der Teams |
| `src/f1_replay/terrain.py` | Gelände rund um die Strecke für die 3D-Ansicht |
| `src/f1_replay/vehicle.py` | Fahrzeugmodell für die 3D-Ansicht, alle Kennwerte stehen oben |
| `src/f1_replay/server.py` | HTTP-Schnittstelle |
| `src/f1_replay/static/` | Oberfläche (JavaScript ohne Build-Schritt) |
| `src/f1_replay/static/vendor/three/` | [three.js](https://threejs.org) 0.188, unverändert, MIT-Lizenz |

Eine weitere Quelle wie FastF1 braucht eine Klasse, die `DataSource` aus `base.py` erfüllt, und wird
in `cli.py` eingesetzt. FastF1 verlangt für Telemetrie seit Oktober 2026 ein F1TV-Abo.

Tests:

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
```
