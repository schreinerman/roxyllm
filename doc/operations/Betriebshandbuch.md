# Betriebshandbuch - RoxyLLM

| Version | Datum | Autor |
|---|---|---|
| 0.1 (llmproxy 0.1.0) | 2026-12-12 | RoxyLLM project (MAInu agent, Task #0008) |
| 0.2 (RoxyLLM 0.2.0) | 2026-12-16 | RoxyLLM project (MAInu agent, Tasks #0026/#0027: Umbenennung auf RoxyLLM, ein CLI-Tool `roxyllm`, Wheel-Build) |
| 0.3 (RoxyLLM 0.3.1) | 2026-12-26 | RoxyLLM project (MAInu agent, Task #0078) |
| 0.4 (RoxyLLM 0.3.2) | 2026-12-26 | RoxyLLM project (MAInu agent, Task #0086) |
| 0.5 (RoxyLLM 0.3.3) | 2026-12-26 | RoxyLLM project (MAInu agent, Task #0091) |
| 0.6 (RoxyLLM 0.3.4) | 2026-12-30 | RoxyLLM project (MAInu agent, Task #0101: publish RoxyLLM 0.3.4) |

## 1 Einleitung und Zweck

**RoxyLLM** ist ein einzelner Proxy-Endpunkt vor heterogenen LLM-Providern
(oMLX, ollama, mtplx, vmlx, llama.cpp, lm-studio, vllm, ...). Der Proxy:

- authentifiziert Clients mit eigenen Proxy-Schlüsseln (Proxy Authentication Keys),
- bildet jeden Schlüssel auf ein Konto (Account) mit einem ausgewählten
  Provider-/Modell-Set ab,
- leitet Anfragen mit den registrierten Provider-Zugangsdaten weiter — der
  Client-Schlüssel wird **nie** weitergereicht,
- exportiert gebrauchsfertige `openconfig.json`-Client-Konfigurationen im
  opencode-Config-Format (authentifizierter Download).

Die Verwaltungs-Oberfläche ist Web-UI/API/CLI-basiert. Zielgruppe: der
Projektbetreiber (betreibt den Proxy) und
Proxy-Clients (Menschen und KI-Agenten, z. B. opencode). RoxyLLM selbst
macht **keine** Inferenz und hostet keine Modelle.

Dieses Handbuch beschreibt Installation, Konfiguration, Betrieb,
Überwachung, Sicherung, Wartung, Sicherheit und Fehlerbehebung.

## 2 Systemuebersicht

```mermaid
flowchart LR
  Client["Proxy-Client (opencode, Agents)"] -->|"Proxy-Key (Bearer)"| Proxy["RoxyLLM (FastAPI, src/roxyllm/proxy/)"]
  Proxy -->|"weitergeleitete Requests mit Provider-Credentials"| Providers["LLM-Provider (oMLX, ollama, mtplx, vmlx, llama.cpp, lm-studio, vllm, ...)"]
  subgraph LP["RoxyLLM (src/roxyllm/)"]
    Proxy
    CLI["CLI (src/roxyllm/__main__.py)"] --> PV["Provider-Registry (src/roxyllm/providers/)"]
    DISC["Model-Discovery (src/roxyllm/discovery/)"] --> PV
    PV --> ST["Storage (src/roxyllm/storage/)"]
    DISC --> ST
  end
  ST --> CFG[("config.json: Provider, Modelle, Konten, Proxy-Key-Hashes")]
  ST --> SEC[("secrets.json: Provider-Credentials (0600)")]
```

Bausteine (echte Modulnamen):

| Baustein | Verantwortung |
|---|---|
| `roxyllm proxy` CLI (`src/roxyllm/__main__.py`) | Kommandozeilen-Verwaltung: `provider`, `model`, `account`, `key`, `serve` |
| roxyllm.storage (`src/roxyllm/storage/`) | Datenmodelle (pydantic) + ConfigStore (`config.json`) und SecretsStore (`secrets.json`); atomare JSON-Writes |
| Provider-Registry (`src/roxyllm/providers/`) | Provider registrieren/entfernen; erweiterbare Adapter (oMLX, ollama, mtplx, vmlx, llama.cpp, lm-studio, vllm) |
| Model-Discovery (`src/roxyllm/discovery/`) | Modelle pro Provider scannen; Parameter auto-erkennen oder manuell setzen |
| Proxy-Server (`src/roxyllm/proxy/`) | HTTP-Oberfläche (FastAPI): Auth, Account-Scoping, Forwarding, openconfig-Export |
| Web-Schnittstelle (`src/roxyllm/proxy/webserver.py`) | Eigener Port für Operatoren (Task #0016): Web-UI wird unter `/` und `/ui` ausgeliefert (`/webui` leitet weiter auf `/` — Task #0035), Management-API `/api/v1/*`, `/health`, openconfig-Download (baseURL zeigt auf den Proxy-Port) |

HTTP-Endpunkte (Vertrag: `project/openapi/roxyllm.yaml`). Der **Proxy**
lauscht auf `--host`/`--port` (Standard `0.0.0.0:8000`), die
**Web-Schnittstelle** auf `--web-host`/`--web-port` (Standard
`0.0.0.0:80`) und die **Bridge**-Oberfläche auf
`--bridge-host`/`--bridge-port` (Standard-Host `0.0.0.0`, Port = Proxy-Port).
Die Umgebungsvariablen `LLMPROXY_PORT`, `LLMPROXY_WEB_PORT` und
`LLMPROXY_BRIDGE_PORT` setzen die jeweiligen Ports; CLI-Flags haben Vorrang.
Oberflächen teilen einen Listener und eine App nur bei gleichem vollständigem
Bind-Host UND Port. Gleiche numerische Ports auf verschiedenen Hosts bleiben
unabhängige Listener. Ein weggelassener WebUI-/Bridge-Host uebernimmt den
Host einer geteilten Oberfläche; ein eigener Listener verwendet standardmaessig
`0.0.0.0`. Alle Listener laufen in einem Prozess und teilen Stores,
Bridge-Registry und Activity-Tracking.

Bei gemeinsamem Proxy-/WebUI-Listener wird die Web-UI unter `/webui`
ausgeliefert, `/` und `/ui` leiten dorthin weiter (307). `WS /bridge` ist nur
auf einem Listener vorhanden, dessen exaktes Host/Port-Paar die
Bridge-Oberfläche enthält. Ein dedizierter Bridge-only-Listener bietet nur
`GET /health` und `WS /bridge`:

| Endpunkt | Oberfläche | Auth | Zweck |
|---|---|---|---|
| `GET /health` | alle Oberflächen | keine | Liveness-Probe (`{"status": "ok"}`) |
| `GET /v1/models` | Proxy | Proxy-Key | account-skopierte Modellliste |
| `POST /v1/chat/completions` | Proxy | Proxy-Key | Chat-Completion zum Provider weiterleiten |
| `GET /openconfig.json` | Proxy und Web | Proxy-Key | Client-Export im opencode-Format (Web-Kopie: baseURL = Proxy-Port) |
| `GET /`, `GET /ui` | Web | keine | Web-UI-Shell (statische Seite, keine Daten); gemeinsamer Proxy-/WebUI-Listener: Weiterleitung auf `/webui` |
| `GET /webui` | gemeinsamer Proxy-/WebUI-Listener | keine | Web-UI-Shell; Web-only-Listener: Weiterleitung auf `/` |
| `/api/v1/*` | Web (auch gemeinsamer Proxy-/WebUI-Listener) | Management-Token | Konfiguration (Provider, Modelle, Konten, Keys, Bridges) |
| `WS /bridge` | Listener mit Bridge-Oberfläche | Bridge-Token | Provider-Bridge-Verbindung |

## 3 Systemvoraussetzungen

| Komponente | Anforderung |
|---|---|
| Betriebssystem | macOS, Linux oder Windows (WSL / Ubuntu 24.04) — alle Skripte sind cross-platform |
| Python | 3.11 oder neuer (entwickelt und getestet auf 3.13) |
| Paketverwaltung | Entwicklung: `install.sh` (Hard Rule #5); Endnutzer: pip in einer venv oder pipx (unten) |
| Laufzeitumgebung | Virtuelles Python-Umwelt `.venv` (pip); pipx verwaltet eine isolierte Umgebung automatisch |
| Netzwerk | Zugriff auf die registrierten LLM-Provider (HTTP/HTTPS) |
| Listener-Ports | Proxy: `--port` (Standard `8000`, Env `LLMPROXY_PORT`); Web-Schnittstelle: `--web-port` (Standard `80`, Env `LLMPROXY_WEB_PORT`); Bridge: `--bridge-port` (Standard = Proxy-Port, Env `LLMPROXY_BRIDGE_PORT`). CLI-Flags haben Vorrang vor der Umgebung |
| Bind-Hosts und Sharing | Jeder Listener verwendet standardmaessig Bind-Host `0.0.0.0`. Nur ein exakter Bind-Host + Port-Treffer teilt einen Listener; gleiche Ports auf verschiedenen Hosts bleiben unabhängig. Ein weggelassener WebUI-/Bridge-Host uebernimmt den Host einer geteilten Oberfläche. Port 80 ohne Root-Rechte nicht bindbar — dann `--web-port <frei>` wählen |
| Hardware | Minimal — RoxyLLM betreibt keine Inferenz; keine GPU erforderlich |
| Persistenter Speicher | Datenverzeichnis für `config.json` + `secrets.json` (Standard `~/.llmproxy`) |

Runtime-Abhängigkeiten (exakt gepinnt in `requirements.txt`): pydantic==2.14.4,
httpx==0.29.0, fastapi==0.168.0, uvicorn==0.56.0.

## 4 Installation und Deployment

### Entwicklung

Installation (einzig erlaubter Weg für die Entwicklung, idempotent,
wiederholt ausführbar):

```bash
cd project
bash install.sh
```

Das Skript legt `.venv` an, installiert die gepinnten Abhängigkeiten
(`requirements.txt`, `requirements-dev.txt`), installiert das Paket editierbar
(`pip install -e .`) und aktiviert bei vorhandenem Git-Repo den Security-
Pre-Push-Hook (governance STD-006, Skript `scripts/security-check-local.py`).
Zusätzlich optionale (gepinnte) Pipeline-Validierungswerkzeuge: actionlint
und gitlab-ci-local — Fehler dabei sind nur Warnungen.

### Endnutzer-Installation als CLI

Für eine normale CLI-Installation mit pip in einer virtuellen Umgebung:

```bash
python3 -m venv .venv && source .venv/bin/activate
python -m pip install "git+https://github.com/schreinerman/roxyllm.git"
```

Alternativ installiert pipx die CLI isoliert und ohne Aktivierung der
virtuellen Umgebung auf dem PATH:

```bash
pipx install "git+https://github.com/schreinerman/roxyllm.git"
```

Nach einer zukünftigen Veröffentlichung auf PyPI lauten beide Befehle einfach
`python -m pip install roxyllm` beziehungsweise `pipx install roxyllm`. Dies
sind Anweisungen für ein künftiges Release, noch keine Aussage über eine bereits
existierende PyPI-Veröffentlichung. Danach mit `roxyllm proxy --version` und
`roxyllm proxy --help` prüfen.

Build (Syntax-/Import-Check und Distributionen):

```bash
cd project
bash build.sh
```

Das Skript erstellt `dist/roxyllm-<version>-py3-none-any.whl` und
`dist/roxyllm-<version>.tar.gz`. Beide Artefakte sind für eine zukünftige
PyPI-Veröffentlichung geeignet; der Build lädt nichts hoch.

Deployment: Ein Docker-Compose-Stack ist enthalten (`Dockerfile` +
`docker-compose.yml`, Task #0014): Container als Non-Root-User `llmproxy`,
Datenverzeichnis `/data` (benanntes Volume), Management-Token nur via `.env`.
Host-veroeffentlichte Ports und Container-Bind-Ports sind getrennt:

- `LLMPROXY_PORT` ist im Docker-Compose **nur ein Host-Port** fuer den
  veroeffentlichten Proxy-Port (Standard `8000`). Er wird absichtlich nicht
  in den Container uebergeben; der Container-Proxy-Port bleibt `8000`.
- `LLMPROXY_WEB_PORT` ist der **container-seitige** WebUI-Bind-Port (Basis-
  Compose Standard `8000`; lokal ist der Standard `80`).
- `LLMPROXY_WEB_PUBLISH` ist der **host-seitige** veroeffentlichte WebUI-Port
  (Standard `8080`); die Basis-Compose-Datei mappt ihn auf `LLMPROXY_WEB_PORT`.

Die Basis-Datei veroeffentlicht daher Proxy- und WebUI-Host-Mappings, auch
wenn beide Container-Oberflaechen Port `8000` teilen. Im Shared-Modus wird die
Web-UI unter `/webui` ausgeliefert, `/` und `/ui` leiten dorthin weiter
(Task #0035). `LLMPROXY_WEB_PORT` auf einen anderen Container-Port setzen fuer
einen eigenen WebUI-Listener; die Host-Mapping waehlt `LLMPROXY_WEB_PUBLISH`.

Fuer einen dedizierten Bridge-Listener muessen sowohl `LLMPROXY_BRIDGE_PORT`
(container-seitig, Standard `8000`) als auch `LLMPROXY_BRIDGE_PUBLISH`
(host-seitig) gesetzt werden. Dann mit dem optionalen Override starten:

```bash
docker compose -f docker-compose.yml -f docker-compose.bridge.yml up -d --build
```

Beide Variablen sind in `docker-compose.bridge.yml` erforderlich; die
Basis-Datei veroeffentlicht kein zusaetzliches Bridge-Mapping. Beispiel:
`LLMPROXY_BRIDGE_PORT=8001` und `LLMPROXY_BRIDGE_PUBLISH=8081` veroeffentlichen
Host-Port `8081` auf Container-Port `8001`. `bridge_url` verwendet den konfigurierten
Listener-Port, nicht `LLMPROXY_BRIDGE_PUBLISH`; bei abweichendem Host-Mapping
ist fuer `-u` des Bridge-Clients die veroeffentlichte Host-URL zu verwenden.
Teilt die Bridge einen bestehenden Listener, ist kein zusaetzliches
Bridge-Mapping noetig. Alle HOST-Publikationen muessen unterschiedliche Werte
haben; eine Aenderung nur des Container-Ports loest keinen Host-Port-Konflikt.
Der Container-Healthcheck verwendet Host und Client-IP `127.0.0.1`; bei
restriktiven Allowlists diese Werte aufnehmen oder den Healthcheck bewusst
ueberschreiben, anstatt die Netzwerk-Grenze still zu deaktivieren.
`LLMPROXY_ALLOWED_HOSTNAMES` und `LLMPROXY_ALLOWED_IPS` werden aus `.env` in den
Container weitergereicht und gelten fuer jeden Listener. Eine Service-Definition
(z. B. systemd-Unit) ist
nicht im Repo (TBD — der Betreiber fugt sie hinzu).
Die drei DevSecOps-Pipelines (`.github/workflows/ci.yml`, `.gitlab-ci.yml`,
`azure-pipelines.yml`) bauen, testen und scannen das Projekt; ein
automatisiertes Deployment ist enthalten (TBD).

## 5 Konfiguration

| Variable / Datei | Zweck | Standardwert |
|---|---|---|
| `LLMPROXY_DATA_DIR` | Verzeichnis des persistenten Speichers (`config.json` + `secrets.json`) | `~/.llmproxy` |
| `.env` (Vorlage `.env.example`) | lokale Konfiguration, z. B. `LLMPROXY_DATA_DIR` — niemals committen | existiert nicht (anlegen) |
| `serve --host` | Bind-Adresse des Proxy-Servers | `0.0.0.0` |
| `serve --port` | Bind-Port des Proxy-Servers (Client-Endpunkte); Umgebung: `LLMPROXY_PORT` (das Flag hat Vorrang) | `8000` |
| `serve --web-host` | Bind-Adresse der Web-UI; bei weggelassenem Host und gemeinsamem Proxy-Host/Port wird der Proxy-Host uebernommen | `0.0.0.0` |
| `serve --web-port` | Bind-Port der Web-Schnittstelle; Umgebung: `LLMPROXY_WEB_PORT` (das Flag hat Vorrang); gleicher Bind-Host und Port wie Proxy = gemeinsamer Listener | `80` |
| `serve --bridge-host` | Bind-Adresse der Bridge; bei weggelassenem Host und gemeinsamem Proxy-/WebUI-Host/Port wird der Host dieser Oberflaeche uebernommen | `0.0.0.0` |
| `serve --bridge-port` | Bind-Port der Bridge; Umgebung: `LLMPROXY_BRIDGE_PORT` (das Flag hat Vorrang); Standard = Proxy-Port; exaktes Host/Port-Sharing | Proxy-Port |
| `serve --allowed-hostname` / `LLMPROXY_ALLOWED_HOSTNAMES` | Optionale exakte normalisierte Host-Header-Hostnames; wiederholbare CLI-Option oder kommagetrennter Env-Wert | leer (alle erlauben) |
| `serve --allowed-ip` / `LLMPROXY_ALLOWED_IPS` | Optionale exakte normalisierte ASGI-Client-IPs; wiederholbare CLI-Option oder kommagetrennter Env-Wert | leer (alle erlauben) |
| `LLMPROXY_SECURITY_CONTACT` (+ `_EXPIRES`, `_ENCRYPTION`, `_POLICY`, `_ACKNOWLEDGMENTS`, `_CANONICAL`, `_LANGUAGES`) | Felder der RFC-9116-`security.txt` unter `/.well-known/security.txt` (Alias `/security.txt`); docker-compose.yml gibt sie aus `.env` weiter (Task #0040). `_CONTACT` ist erforderlich (`mailto:`/`https:`/`callto:`-URI); nicht gesetzt/ungueltig = der Endpunkt antwortet mit 404 | nicht gesetzt (404) |

Provider-, Konto- und Schlüssel-Konfiguration erfolgt **nicht** über Dateien
des Betriebs, sondern über die CLI, die authentifizierte Management-API oder
die Web-UI. Provider-Zugangsdaten werden in der CLI nur per
`--credential-stdin` oder `--credential-env VAR` übergeben — nie als
Kommandozeilenargument (HARD-003). Web-UI und Management-API akzeptieren
write-only-Zugangsdaten und geben sie nie zurück. Task #0068 ergänzt
`PUT/DELETE /api/v1/providers/{provider_id}/credential`, um nur die
Zugangsdaten zu setzen, zu ersetzen oder zu entfernen, während Provider und
Modelle erhalten bleiben. Proxy-Schlüssel werden nur als SHA-256-Hashes
gespeichert. Dieses Handbuch enthält bewusst keine Secret-Werte.

## 6 Start, Stopp und Neustart

Start (lokaler Betrieb):

```bash
roxyllm proxy serve            # Proxy + Bridge auf 0.0.0.0:8000, Web-UI auf 0.0.0.0:80
# Port 80 ohne Root-Rechte nicht bindbar - dann abweichenden Web-Port waehlen:
roxyllm proxy serve --port 8000 --web-port 8080
# Ein Listener nur bei exakt gleichem vollstaendigem Bind-Host und Port:
roxyllm proxy serve --host 0.0.0.0 --port 8000 \
  --web-host 0.0.0.0 --web-port 8000 \
  --bridge-host 0.0.0.0 --bridge-port 8000
# Drei unabhaengige Listener:
roxyllm proxy serve --host 0.0.0.0 --port 8000 \
  --web-host 0.0.0.0 --web-port 8080 \
  --bridge-host 0.0.0.0 --bridge-port 8001
# Ports aus der Umgebung (CLI-Flags haben Vorrang):
LLMPROXY_PORT=8000 LLMPROXY_WEB_PORT=8080 \
  LLMPROXY_BRIDGE_PORT=8001 roxyllm proxy serve
```

Nach der Installation steht der Entry-Point `roxyllm` direkt im aktiven venv
(bzw. auf dem PATH einer pipx-Installation) zur Verfügung.

Stopp: Prozess beenden (Strg-C im Vordergrund bzw. `SIGTERM`); uvicorn
fährt sauber herunter. Es gibt keinen Daemon-Manager und keine
Service-Definition im Repo (TBD — z. B. systemd-Unit würde der Betreiber
hinzufügen).

Neustart: Stopp und Start wiederholen. Daten bleiben im
`LLMPROXY_DATA_DIR` erhalten (atomic writes, kein separater DB-Dienst).

## 7 Bridge: lokale LLM-Provider einbinden

Lokale LLM-Provider hinter NAT/Firewall (Laptop, Heimserver — z. B.
llama.cpp, vLLM, LM Studio) werden ueber den Provider-Bridge (Task #0015,
ADR-0003) eingebunden: die `roxyllm bridge`-CLI verbindet sich
**ausgehend** per WebSocket (`WS /bridge`; bei https-Proxy-URL automatisch
verschluesselt `wss://`) mit dem Proxy. Der Client verbindet sich ausgehend,
deshalb ist auf der Maschine des lokalen Providers kein eingehender Port
noetig und nichts im lokalen Netzwerk zu installieren. Der serverseitige
`WS /bridge`-Listener muss jedoch fuer den Bridge-Client erreichbar sein. Teilt
die Bridge einen bestehenden Proxy- oder WebUI-Listener, muss dieser erreichbar
und veroeffentlicht sein. Ein dedizierter Bridge-only-Listener muss ebenfalls
erreichbar und in Docker auf dem Host veroeffentlicht sein; verwenden Sie den
optionalen Compose-Override aus Kapitel 4.

Die Antwort auf `POST /api/v1/bridges` enthaelt `bridge_url` (oder `null`, wenn
der App-Factory kein Bridge-Port uebergeben wurde). Es ist eine HTTP(S)-URL des
konfigurierten Bridge-Listeners. Geteilte Management-/Bridge-Listener verwenden
den Request-Origin. Ein dedizierter Listener verwendet seinen konfigurierten
Port und expliziten Bind-Host; bei Wildcard-Binds wird der Request-Hostname
verwendet. Dadurch bleibt auch bei gleichem numerischen Port auf einem anderen
Host der richtige Listener erhalten. Die Web-UI verwendet diese URL im erzeugten
`roxyllm bridge -u ...`-Befehl und faellt bei fehlendem `bridge_url` oder einem
`null`-Wert auf den eigenen Same-Origin-Fallback zurueck (direkte App-Factory-
Nutzung). Die CLI wandelt die HTTP-Listener-URL in `ws://` beziehungsweise
`wss://` um und haengt `/bridge` an.

Ablauf:

```bash
# 1. Bridge-Token erzeugen (auf der Proxy-Maschine). Zwei Wege:
#    a) CLI - VOR dem Proxy-Start, damit der laufende Server den
#       Eintrag sieht:
roxyllm proxy bridge add --label laptop
#       -> Plaintext-Token wird GENAU EINMAL ausgegeben; gespeichert wird
#          nur der SHA-256-Hash (wie bei Proxy-Keys).
#    b) Web-UI (Abschnitt "Bridges", Login mit Management-Token) - auch
#       WAHREND der Server laeuft (nutzt die Management-API): Token wird
#       genau einmal angezeigt inkl. fertigem `roxyllm bridge ...`-Befehl;
#       die Liste zeigt Online/Offline-Status und einen Widerrufen-Knopf.

# 2. Bridge auf der Maschine des lokalen Providers starten:
roxyllm bridge -u https://proxy.example.com \
  -t <bridge-token> -p http://127.0.0.1:8000/
#    Empfohlen statt -t: --token-env VAR (argv ist auf den meisten
#    Systemen fuer andere Benutzer lesbar). Das Token wird nie geloggt.
#    Die CLI verbindet sich automatisch neu (Backoff 1 s bis 30 s) und
#    gibt bei einem widerrufenen Token sofort auf (kein Endlos-Retry).
#    Task #0034: Alle Parameter koennen auch in einer Config-JSON-Datei
#    liegen (-w bridge.json ... schreibt sie, -c bridge.json startet aus
#    ihr) und die Bridge kann mit -d als Daemon im Hintergrund laufen
#    (Log per --daemon-log, Standard ./roxyllm-bridge.log).

# 3. Modelle durch den Bridge scannen und wie jeden anderen Provider
#    verwenden (Konto-Auswahl, Proxy-Key, openconfig.json):
roxyllm proxy model scan bridge-<token_id>
```

Der eingebundene Provider ist ein vollwertiger Provider
(`bridge-<token_id>`, Typ `bridge`); ein erneuter Verbindungsversuch
aktualisiert den Datensatz unterveral (gescannte Modelle bleiben
erhalten). Durch den Bridge wandern ausschliesslich die vom Proxy selbst
gebauten Anfragen (Modelliste, Chat-Completions) — kein Client-Proxy-Key,
keine am Proxy gespeicherte Provider-Credential und kein Bridge-Token
erreicht den lokalen Provider (HARD-001/HARD-003). Benoetigt der LOKALE
Provider selbst einen API-Key, kann er der Bridge mit
`--provider-key-env VAR` (oder `--provider-key KEY`) mitgegeben werden
(Task #0033): die Bridge sendet ihn nur als `Authorization: Bearer` an den
lokalen Provider — er wandert nie durch den Bridge-Tunnel, wird am Proxy
nie gespeichert und nie geloggt.

Widerruf: `roxyllm proxy bridge revoke <token_id>` (CLI) oder
`DELETE /api/v1/bridges/<token_id>` (Management-API — trennt eine live
verbundene Bridge sofort). Eine widerrufene Bridge antwortet mit HTTP 503
("bridge offline"); der Provider-Datensatz bleibt erhalten.

## 8 Ueberwachung und Logging

- **Health-Check:** `GET /health` liefert `{"status": "ok"}` ohne
  Authentifizierung auf Proxy-, WebUI- und Bridge-only-Listenern. Die Web-UI-
  Shell und die konfigurierte `security.txt` sind ebenfalls nicht authentifiziert.
- **Logs:** Keine eigene Log-Datei im Projekt definiert. Der Proxy-Server
  (uvicorn) loggt auf stdout/stderr; der Betreiber leitet diese um (z. B.
  systemd/journald oder Redirect) — Log-Pfade: TBD.
- **Metriken:** Kein Metrik-Endpunkt integriert (TBD).
- **Sicherheits Logs:** Proxy-Schlüssel und Provider-Credentials werden
  nie geloggt; Provider-Antwortkörper werden vor der Ausgabe an den Client
  gegen Credentials redigiert (HARD-003).

## 9 Datensicherung und Wiederherstellung

Persistente Daten liegen vollständig in einem Verzeichnis
(`LLMPROXY_DATA_DIR`, Standard `~/.llmproxy`):

| Datei | Inhalt | POSIX-Rechte |
|---|---|---|
| `config.json` | Provider, Modelle, Konten, Proxy-Key-**Hashes**, Bridge-Token-**Hashes** | `0600` |
| `secrets.json` | Provider-Credentials (write-only) | `0600` |
| `usage.json` | Persistent PP/TG token usage counters (Task #0087) | `0600` |

Das Verzeichnis selbst hat unter POSIX `0700`. Es gibt keine Datenbank und
keine Volumes — Datensicherung ist eine Kopie des Datenverzeichnisses:

```bash
# Sicherung (Beispiel; Pfad anpassen)
cp -a "$LLMPROXY_DATA_DIR" /backup/roxyllm-data-$(date +%F)
# Wiederherstellung: Verzeichnis zurückspielen und LLMPROXY_DATA_DIR setzen
```

Wiederherstellung: Datenverzeichnis an die alte (oder neue, per
`LLMPROXY_DATA_DIR`) Stelle zurückspielen; RoxyLLM startet damit mit dem
gesicherten Stand. Plaintext-Proxy-Schlüssel sind **nicht** gespeichert
(nur Hashes) — bei Verlust eines Schlüssels einen neuen erstellen (Abschnitt 12).

## 10 Wartung und Updates

- **Abhängigkeiten:** Alle Pins liegen in `project/requirements.txt`,
  `project/requirements-dev.txt` und `project/pyproject.toml`. Update = Pin
  ändern und `bash install.sh` erneut ausführen (einziger Installationspfad).
- **Verifikation vor Deployment:** `bash build.sh` (Byte-Compile-Check) und
  die Test-Suite (`pytest` im Projekt-venv) ausführen; Security-Checks über
  `scripts/security-check-local.py` (läuft auch als Git-Pre-Push-Hook).
- **Pipelines:** Die drei DevSecOps-Pipelines laufen pro Merge Request
  (Lint, Test, Build, pip-audit, gitleaks, semgrep, CycloneDX-SBOM + grype,
  trivy).
- **Migrationen:** Bislang keine Datenbank-Migrationen (JSON-Dateien,
  atomare Writes). Schema-Änderungen an den Datenmodellen: TBD.

## 11 Sicherheit

- **Authentifizierung:** Jeder DATEN-Endpunkt erfordert
  `Authorization: Bearer <proxy key>`. Ohne/falschen Schluessel: 401 mit
  `WWW-Authenticate: Bearer`-Challenge. Nicht authentifiziert (ohne
  Daten): `/health` (Liveness), die Web-UI-Routen und die
  bereitergestellte `/.well-known/security.txt` (oeffentliche
  Kontaktdaten, Task #0040).
- **Schlüssel-Handling:** Proxy-Keys werden nur als SHA-256-Hashes
  gespeichert und in Konstantzeit verglichen (`hmac.compare_digest`).
  Generierte Keys werden bei der Erstellung **genau einmal** im Terminal
  ausgegeben (Key Delivery) und nie wieder geloggt, gelistet oder angezeigt.
  Vom Betreiber gelieferte Keys nur per `--key-stdin`/`--key-env`, nie per
  argv.
- **Credential-Isolation (HARD-001):** Provider-Credentials werden nur
  serverseitig aus dem SecretsStore (Registrierung oder Credential-Update)
  aufgelöst; der Client-Schlüssel wird nie weitergereicht.
  Provider-Antwortkörper werden vor der Client-Ausgabe redigiert.
- **Account-Scoping (HARD-004):** Ein Schlüssel erreicht nur Provider und
  Modelle, die im jeweiligen Konto ausgewählt sind; eine leere Auswahl
  erreicht nichts (secure by default).
- **Alias-Bindings (Task #0044, ADR-0005):** Teilt ein Name (Model-ID oder
  Alias) sich auf mehrere erreichbare Modelle eines Kontos, kann das Konto
  diesen Namen auf ein `<provider_id>/<model_id>` binden
  (`Account.alias_targets`, gesetzt im Web-UI-Kontoeditor oder per
  `PUT /api/v1/accounts/{id}/selection`). Ein Binding wirkt nur, solange
  das gebundene Modell erreichbar bleibt; eine Auswahländerung verwirft
  Bindings, die unerreichbar werden (fail secure). Ohne Binding antwortet
  die Anfrage wie bisher mit 400 und nennt die vollständigen Referenzen.
- **Dateirechte:** Datenverzeichnis `0700`, Dateien `0600` unter POSIX;
  unter Windows greifen die Profil-ACLs.
- **Bind-Exposition (Task #0079):** Jede Oberflaeche verwendet standardmaessig
  Bind-Host `0.0.0.0`. `--host`, `--web-host` oder `--bridge-host` explizit
  setzen, um einen Listener auf Loopback oder ein bestimmtes Interface
  zu beschraenken. TLS, Firewall-Regeln und die optionalen Allowlists unten
  fuer die Netzwerk-Exposition verwenden.
- **Netzwerk-Allowlists (Task #0079):** Optionale exakte Allowlists gelten fuer
  HTTP- und WebSocket-Requests auf jedem Listener. Host-Header-Hostnames werden
  ohne Port oder abschliessenden Punkt case-insensitiv geprueft; Client-IPs
  werden als normalisierte IP-Adressen geprueft. Wiederholbare Optionen
  `--allowed-hostname` und `--allowed-ip` oder kommagetrennte
  `LLMPROXY_ALLOWED_HOSTNAMES` und `LLMPROXY_ALLOWED_IPS` verwenden. Leere oder
  nicht gesetzte Listen erlauben alle; bei beiden gesetzten Listen muessen beide
  Pruefungen bestehen. Abgelehnte HTTP-Requests antworten mit 403, abgelehnte
  WebSockets schliessen mit 4403. Diese Pruefungen ersetzen keine
  Proxy-/Bridge-Authentifizierung oder TLS.
- **Pipeline-Security (STD-005/STD-006):** gitleaks (Secrets), semgrep
  (SAST), pip-audit (Abhängigkeiten), CycloneDX-SBOM + grype, trivy
  (IaC/Config); lokaler Pre-Push-Hook.
- **Bridge-Token (Task #0015):** Eigene Credential-Klasse wie die
  Proxy-Keys: 256 Bit Entropie (`secrets`), nur als SHA-256-Hash gespeichert,
  Konstantzeit-Vergleich, Plaintext genau einmal bei der Erstellung
  ausgegeben. Das Token authentifiziert NUR die Bridge-Verbindung — es
  erreicht weder `/v1/*` (Clients) noch `/api/v1/*` (Operatoren). Der
  CLI-Parameter `-t` setzt das Token in argv (Prozessliste/Shell-Historie);
  `--token-env VAR` ist die empfohlene Übergabe.
- **Vertraulichkeit:** Provider-Credentials und Proxy-Key-Material niemals in
  Logs, Fehlermeldungen oder Exports schreiben — Ausnahme: der eigene
  Proxy-Key des Clients im `openconfig.json`-Export (REQ-100). Bridge-Frames
  (inkl. hello mit dem Token) werden nie geloggt.
- **Schwachstellen-Offenlegung (EU CRA, Task #0040):** Die CVD-Policy des
  Herstellers fuer das RoxyLLM-Produkt ist `doc/security/cvd-policy.md`
  (info@io-expert.com). Jeder Betrieb muss eine gueltige `security.txt`
  selbst bereitstellen: RoxyLLM served sie unter
  `/.well-known/security.txt` (Alias `/security.txt`) aus den
  `LLMPROXY_SECURITY_*`-Umgebungsvariablen (Kapitel 5); ohne
  `LLMPROXY_SECURITY_CONTACT` antwortet der Endpunkt mit 404 — RoxyLLM
  erfindet keine Offenlegungsdaten. Das vollstaendige CRA-Artefaktset
  (Compliance-Check, Risikobewertung, Annex-I-Beguendung, SBOM-Policy,
  Secure-Update-Policy, EU-Konformaerklarungs-Entwurf) liegt in
  `doc/security/`.

## 12 Stoerungsbehebung

| Symptom | Ursache | Massnahme |
|---|---|---|
| `ERROR: virtual environment missing. Run: bash install.sh` | `.venv` fehlt | `bash install.sh` im `project/`-Ordner ausführen |
| `ERROR: python3 not found` | Python < 3.11 fehlt | Python 3.11+ installieren, dann `install.sh` |
| HTTP 401 bei API-Aufruf | Proxy-Key fehlt, falsch oder widerrufen | Key prüfen (`roxyllm proxy key list`); bei Verlust neuen Key erzeugen (`roxyllm proxy key add <account_id>` — Plaintext wird nicht gespeichert, nur einmal ausgegeben) |
| Modell mit einem Key nicht erreichbar (404/Fehler) | Modell liegt außerhalb der Account-Auswahl (HARD-004) | Auswahl mit `roxyllm proxy account select <account_id> ...` korrigieren |
| Provider nicht auffindbar: `provider '<id>' is not registered` | Provider nicht registriert | `roxyllm proxy provider add --type ... --name ... --base-url ... --credential-stdin` |
| Port bereits belegt | `serve --port`, `--web-port` oder `--bridge-port`-Adresse ist belegt | Fuer die betroffene Oberflaeche einen anderen Port waehlen (jeder eindeutige Host/Port-Listener wird vor dem Start gebunden — eine belegte Adresse bricht den Start sauber ab) |
| `cannot bind 0.0.0.0:80: ... Permission denied` | Port 80 ohne Root-Rechte (Standard-WebUI-Port) | `--web-port <frei>` verwenden (z. B. 8080) oder als Root/Admin starten |
| HTTP 403 oder WebSocket-Close 4403 | Request-Hostname oder Client-IP steht nicht in der konfigurierten Allowlist | `LLMPROXY_ALLOWED_HOSTNAMES` / `LLMPROXY_ALLOWED_IPS` oder die CLI-Allowlist-Flags pruefen; leere Listen erlauben alle |
| Bridge-Client kann nicht verbinden | Ein dedizierter serverseitiger Bridge-Listener ist nicht erreichbar oder veroeffentlicht | Die zurueckgegebene `bridge_url` verwenden; mit dem optionalen Compose-Override `LLMPROXY_BRIDGE_PUBLISH` auf `LLMPROXY_BRIDGE_PORT` veroeffentlichen oder einen bestehenden Listener teilen |
| Forwarding-Zeitüberschreitung | Provider antwortet langsam | Timeout liegt fix bei 120 s (`FORWARD_TIMEOUT` in `src/roxyllm/proxy/forwarding.py`); Provider-Erreichbarkeit prüfen |
| Manuelle Modell-Parameter nach Re-Scan verworfen | Früherer Fehler in `persist_scan` (behoben, Task #0003) | Projekt aktualisieren; Regressionstests decken den Fall ab |
| Secret-Warning beim Push | Pre-Push-Hook (STD-006) fand Befund | Meldung von `scripts/security-check-local.py` lesen und Befund beheben |
| Chat-Anfrage liefert HTTP 503 "bridge offline" | Die Bridge des Providers ist nicht verbunden (aus, widerrufen oder neu verbunden) | `roxyllm proxy bridge list` (Status) bzw. `GET /api/v1/bridges` pruefen; `roxyllm bridge` auf der Provider-Maschine neu starten; bei widerrufenem Token neuen Token erzeugen (Abschnitt 7) |
| `roxyllm bridge`: "the proxy rejected the bridge token" | Token widerrufen oder falsch | Token pruefen (`roxyllm proxy bridge list`), ggf. neues Token erzeugen; die CLI wiederholt dies nicht absichtlich |
| Bridge verbindet sich, aber der Proxy sieht den Token-Eintrag nicht | Token per CLI nach dem Proxy-Start erzeugt (der Server cached das Verzeichnis beim Start) | Proxy neu starten oder Token ueber die Management-API (`POST /api/v1/bridges`) erzeugen |

## 13 Kontakte und Verantwortlichkeiten

| Rolle | Name / Team | Kontakt |
|---|---|---|
| Projektlead / Owner | TBD (in `system-model.json` als Lane "TBD (owners)" geführt) | TBD |
| Entwicklung | RoxyLLM-Projekt (MAInu-gestützt) | TBD |
| Betrieb | Der Projektbetreiber (Owner des Datenverzeichnisses) | TBD |

## 14 Glossar

| Begriff | Bedeutung |
|---|---|
| Proxy-Key | Authentifizierungsschlüssel des Clients gegenüber RoxyLLM; gespeichert nur als SHA-256-Hash |
| Bridge-Token | Einmal-Token (256 Bit, nur als Hash gespeichert), mit dem die `roxyllm bridge`-CLI ihre ausgehende Verbindung zum Proxy authentifiziert (Task #0015) |
| roxyllm bridge | Subkommando des einzigen CLI-Tools `roxyllm` (Task #0026; ehemals `llm-proxy-bridge`): bindet einen lokalen LLM-Provider ueber eine ausgehende WebSocket-Verbindung in den Proxy ein (`-u` Proxy-URL, `-t` Token, `-p` lokale Provider-URL) |
| WS /bridge | Serverseitiger WebSocket-Endpunkt auf einem Listener mit Bridge-Oberfläche; die `roxyllm bridge`-CLI verbindet sich ausgehend damit (`ws://`/`wss://` aus der HTTP-Listener-URL abgeleitet); Uebergabeprotokoll in `src/roxyllm/bridge/server.py` dokumentiert |
| Account (Konto) | Zuordnung eines Proxy-Keys zu einem erlaubten Provider-/Modell-Set |
| Provider | LLM-Backend (oMLX, ollama, mtplx, vmlx, llama.cpp, lm-studio, vllm, ...), an dem RoxyLLM registriert ist |
| Adapter | Provider-spezifischer Übersetzer im `AdapterRegistry` (erweiterbar) |
| Provider-Credential | Zugangsdaten des Providers; nur im SecretsStore (`secrets.json`), write-only |
| openconfig.json | Client-Export im opencode-Config-Format (`$schema: https://opencode.ai/config.json`) |
| ConfigStore / SecretsStore | Die beiden JSON-Stores im Datenverzeichnis (`config.json` bzw. `secrets.json`) |
| LLM | Large Language Model |
| SBOM | Software Bill of Materials (CycloneDX) |
| SAST | Static Application Security Testing (semgrep) |
| CRA / NIS2 | EU Cyber Resilience Act (VO (EU) 2024/2847) bzw. Network and Information Security Directive |
