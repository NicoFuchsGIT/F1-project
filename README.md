# F1 Replay

Zwei Formel-1-Autos in einer Rennrunde vergleichen, animiert aus der Vogelperspektive.

- **Ghost-Duell:** Beide starten gleichzeitig an der Ziellinie. Man sieht, wo wer Zeit gewinnt.
- **Rennsituation:** Beide fahren mit dem echten Abstand aus dem Rennen.
- **Kamera:** ganze Strecke oder Nahansicht, die einem Auto folgt.
- **g-Kräfte:** Bremsen, Beschleunigen und Kurven als Punkt im Kreis, dazu die Höchstwerte der Runde.
- **Werte:** Abstand, Speed, Gang, Gas und Bremse live, dazu Diagramme über die Runde. Die Strecke
  ist in der Farbe des Fahrers eingefärbt, der im jeweiligen Abschnitt schneller war.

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

Die Daten kommen von [OpenF1](https://openf1.org), ohne Konto und für Rennen ab 2023. Geladene Runden
liegen in `~/.cache/f1-replay` (änderbar über `F1_REPLAY_CACHE`) und öffnen sich danach sofort.
Während einer laufenden F1-Session sperrt OpenF1 den freien Zugriff.

Wie genau ist das?

- **An der Ziellinie exakt.** Der Abstand ist dort auf die offiziellen Rundenzeiten geeicht, an den
  Sektorgrenzen auf die offiziellen Sektorzeiten, sofern diese in sich stimmig sind.
- **Dazwischen auf etwa 0,1 s.** Positionen gibt es nur rund viermal pro Sekunde.
- **Seitlich gar nicht.** Die Quelle kennt nur die Position entlang der Strecke. Ideallinien oder wer
  innen fährt, lässt sich nicht ablesen. Links und rechts im Bild ist symbolisch.
- **g-Kräfte sind berechnet, nicht gemessen.** Bremsen und Beschleunigen folgen aus dem Speed. Für die
  Kurvenkraft wird eine Fahrlinie geschätzt, die bis zu 4,5 m von der Streckenmitte abweicht. Sie ist
  für beide Autos gleich, Unterschiede kommen also nur vom Tempo. Kurze Spitzen fallen durch die
  Glättung kleiner aus, überhöhte Kurven und Bodenwellen fehlen, und bei Funklücken sind einzelne
  Ausreißer möglich.

## Aufbau

| Datei | Aufgabe |
|---|---|
| `src/f1_replay/sources/base.py` | Schnittstelle, die jede Datenquelle erfüllen muss |
| `src/f1_replay/sources/openf1.py` | OpenF1 abrufen und zwischenspeichern |
| `src/f1_replay/replay.py` | Strecke, Fahrtverlauf und Abstände berechnen |
| `src/f1_replay/server.py` | HTTP-Schnittstelle |
| `src/f1_replay/static/` | Oberfläche (JavaScript ohne Build-Schritt) |

Eine weitere Quelle wie FastF1 braucht eine Klasse, die `DataSource` aus `base.py` erfüllt, und wird
in `cli.py` eingesetzt. FastF1 verlangt für Telemetrie seit Oktober 2026 ein F1TV-Abo.

Tests:

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
```
