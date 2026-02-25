# Lokale Testing-Umgebung (ohne Docker)

## 1) Setup
```bash
./scripts/setup_local_test_env.sh
```

Das Script macht:
- `.venv` erstellen
- Dependencies (`requirements-dev.txt`) installieren
- SQLite-Tabellen initialisieren
- Demo-Daten einspielen

## 2) Tests ausführen
```bash
source .venv/bin/activate
pytest -q
```

## 3) Backend lokal (einmaliger Sync ohne Docker) starten
```bash
source .venv/bin/activate
python main_service.py --once
```

Hinweis: Die Werte können direkt in einer lokalen `.env` im Projektordner hinterlegt sein (wird automatisch geladen) oder als Umgebungsvariablen gesetzt werden (`INFLUXDB_URL`, `INFLUXDB_TOKEN`, `INFLUXDB_ORG`, `INFLUXDB_BUCKET`).

## 4) Frontend lokal starten
```bash
source .venv/bin/activate
python frontend_app.py
```

Dann im Browser öffnen:
- http://127.0.0.1:5001

## 5) Trip Planner testen
In der GUI im Bereich **Trip Planner (Prognose)**:
- Datum setzen
- Zielort eingeben
- Start-SOC/Reserve-SOC anpassen
- **Prognose berechnen** klicken

## Hinweise
- Für echte Geocoding-/Wetterwerte muss Internetzugriff verfügbar sein.
- Bei API-Ausfällen greifen Fallbacks (Coordinates/Home-Loc) statt harter Fehler.


## Optional: Makefile nutzen
```bash
make setup
make test
make run
```

Weitere Targets:
- `make seed` (Demo-Daten erneut einspielen)
- `make clean` (virtuelle Umgebung + Python-Caches löschen)
