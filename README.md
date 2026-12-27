# SupBot 💊

Kleiner Supplement-Tracker für den eigenen VPS:

- **Weboberfläche** mit dem Tagesplan zum Abhaken (mobil bedienbar)
- **Telegram-Bot**, der zu jedem Zeit-Slot erinnert und so lange nachhakt,
  bis du ein Codewort (`genommen`, `erledigt`, …) zurückschreibst
- **Artikel-/Vorratsverwaltung**: jede Packung hat einen Inhalt, jede Einnahme
  bucht ab – daraus berechnet SupBot Reichweite und das Datum, an dem die
  Packung leer ist, und meldet sich rechtzeitig zum Nachbestellen
- **Gewicht**: abends die Waage fotografieren, die Zahl wird per OCR gelesen,
  bestätigt und gespeichert – mit Verlauf, 7-Tage-Mittel und Statistik

Ein einziger Python-Prozess, SQLite als Datenbank, keine externen Dienste außer
der Telegram-API. Auch die Gewichtserkennung rechnet auf dem eigenen Server.

---

## 1. Telegram-Bot anlegen

1. In Telegram [@BotFather](https://t.me/BotFather) anschreiben → `/newbot`
2. Namen und Username vergeben → du bekommst einen Token
   (`123456789:AAE...`) — den brauchst du gleich.
3. Deinen eigenen Bot einmal anschreiben und `/start` senden. SupBot merkt
   sich dann automatisch deine Chat-ID.

## 2. Installation auf dem VPS

> Du lässt Claude Code auf dem VPS arbeiten? Dann gib ihm einfach
> `deploy/VPS-DEPLOY.md` — das Runbook führt Schritt für Schritt durch
> Portwahl, Installation, nginx und certbot, mit Verifikation nach jedem
> Schritt.

```bash
ssh root@dein-vps
apt-get update && apt-get install -y git
git clone https://github.com/Fabian5231/SupBot.git /root/SupBot
cd /root/SupBot
sudo bash deploy/install.sh
```

> Das Repo ist privat – für `git clone` braucht der Server also Zugriff.
> Zwei Wege, siehe [Abschnitt 8](#8-updates-über-git): Deploy-Key (empfohlen)
> oder das Repo öffentlich schalten.

Das Skript legt an:

- den Systembenutzer `supbot`
- `/opt/supbot` mit Virtualenv und Abhängigkeiten
- `/opt/supbot/.env` (aus `.env.example`, mit erzeugtem `SUPBOT_SECRET`)
- den systemd-Dienst `supbot`

Danach die Konfiguration ausfüllen:

```bash
nano /opt/supbot/.env      # Token + Passwort eintragen
systemctl restart supbot
journalctl -u supbot -f    # Logs mitlesen
```

Wichtige Werte in `.env`:

| Variable | Bedeutung |
|---|---|
| `SUPBOT_TELEGRAM_TOKEN` | Token vom BotFather (Pflicht für den Bot) |
| `SUPBOT_TELEGRAM_CHAT_ID` | optional – wird sonst per `/start` gesetzt |
| `SUPBOT_PASSWORD` | Passwort für die Weboberfläche |
| `SUPBOT_SECRET` | Zufallsstring zum Signieren des Login-Cookies |
| `SUPBOT_AUTHGATE_URL` | optional – Prüf-URL des zentralen Logins (authgate), z. B. `http://127.0.0.1:9180/check`; ersetzt dann das Passwort |
| `SUPBOT_TZ` | Zeitzone, Standard `Europe/Berlin` |
| `SUPBOT_HOST` / `SUPBOT_PORT` | Bind-Adresse, Standard `127.0.0.1:8080` |
| `SUPBOT_TESSERACT_CMD` | Pfad zur Tesseract-Binary, leer = automatisch suchen |
| `SUPBOT_WEIGHT_MIN_KG` / `SUPBOT_WEIGHT_MAX_KG` | Plausibilitätsgrenzen der Erkennung |
| `SUPBOT_KEEP_IMAGES` | `0` verwirft die Fotos nach der Erkennung |

## 3. Erreichbar machen

Der Dienst lauscht absichtlich nur auf `127.0.0.1`. Für den Zugriff von außen
nginx als Reverse Proxy davorsetzen und TLS holen:

```bash
cp deploy/nginx.conf.example /etc/nginx/sites-available/supbot
# Domain anpassen
ln -s /etc/nginx/sites-available/supbot /etc/nginx/sites-enabled/
nginx -t && systemctl reload nginx
certbot --nginx -d supplements.deine-domain.de
```

### Zentraler Login (authgate)

Auf dem VPS sitzt SupBot hinter authgate, dem gemeinsamen Login aller
`*.fabian-social.dev`-Apps: Die nginx-Site bindet
`/etc/nginx/snippets/authgate.conf` ein, nur `/healthz` und `/zentrale/`
bleiben ohne Login erreichbar. Mit `SUPBOT_AUTHGATE_URL` prüft die App das
authgate-Cookie zusätzlich selbst (auch bei direktem Zugriff auf
`127.0.0.1`); das eigene Passwort entfällt, `/login` und „Abmelden“ führen
zu `/_auth/login` bzw. `/_auth/logout`. Ändernde Anfragen von anderen
Subdomains werden abgewiesen (403), weil das Cookie für alle gilt.

Ohne Domain: `SUPBOT_HOST=0.0.0.0` setzen und Port 8080 in der Firewall
freigeben – dann läuft es aber unverschlüsselt, also mindestens ein starkes
`SUPBOT_PASSWORD` setzen.

## 4. Benutzung

### Weboberfläche

- **Heute** – die Schale zeigt in 3D, was noch offen ist, ihr Rand ist der
  Fortschritt. Abgehakt wird in der Liste, einzeln oder slotweise, mit
  Rückgängig. Eine Pille in der Schale antippen zeigt ihren Namen, wischen
  schubst sie. Über die Wochenleiste kommst du zu anderen Tagen, bis eine Woche
  voraus. Nach einer Pause ab 4 Tagen steht oben, ob der Vorrat für den
  Neustart reicht.
- **Supplemente** – Name, Marke, Einheit, Artikel-Link, kurzer Text „Was es bringt“, Einnahmeplan (pro Slot
  Menge und Wochentage) und Aussehen der Pille mit 3D-Vorschau. Ohne eigene
  Wahl rät `app/look.py` Form und Farbe aus Name und Einheit. Pausieren statt
  löschen erhält die Historie.
- **Vorrat** – pro Supplement die Dose mit Etikett, dazu Füllstand, Reichweite in
  Tagen und Verbrauch. Antippen öffnet sie groß in 3D: drehen, zoomen, Deckel
  auf. „Im Netz suchen“ holt das echte Etikett, siehe unten. Packungen anlegen,
  Bestand korrigieren, Preise erfassen.
- **Gewicht** – Waage fotografieren, Rahmen über die Zahl ziehen, Wert prüfen
  und speichern. Darunter Kurve mit 7-Tage-Mittel und die Liste der Einträge.
  Gelesen wird die Anzeige direkt über ihre leuchtenden Balken, siehe
  [Abschnitt 6](#6-wie-die-zahl-gelesen-wird). Der Rahmen muss deshalb nicht
  exakt sitzen, enger hilft aber bei Spiegelungen. Seine Position bleibt
  gespeichert. Der erkannte Wert steht vor dem Speichern immer in
  einem Feld mit Plus und Minus in 0,1er-Schritten, eine Fehlerkennung landet
  also nie ungeprüft in der Datenbank. Ein Eintrag je Tag, erneutes Speichern
  überschreibt ihn.
- **Verlauf** – Quote, Serien und volle Tage, der Zeitraum (30, 90 oder 180 Tage)
  als Blister und als Tabelle, dazu die Quote je Supplement.
- **Einstellungen** – Zeit-Slots, Erinnerungsintervall, Ruhezeiten,
  Codewörter, Warnschwelle für den Vorrat, Testnachricht, Pillenbox-Chips.

Ohne WebGL zeigt die Oberfläche einfache SVG-Pillen und einen Balken, alles
andere funktioniert gleich. Bei „Bewegung reduzieren“ steht die 3D-Szene still.

### Echte Dosen im Vorrat

`app/ki.py` fragt Claude, `app/behaelter.py` baut daraus die Dose:

1. Claude sucht das Produkt (Websuche) und nennt Shop-Seiten und Nährwerte.
2. Der Server lädt die Produktfotos dieser Seiten, nur von öffentlichen
   https-Adressen und mit Größenlimit.
3. Claude wählt das beste Foto und misst Dose, Deckel und Etikett aus.
4. Das Etikett wird vom Foto auf den Zylinder abgewickelt und mit Maßen und
   Farben in der Tabelle `containers` gespeichert.

Mit „Eigenes Foto“ entfallen Schritt 1 und 2. Übertragen werden nur Name, Marke,
Einheit, Packungsgröße, Artikel-Link, Hinweis und Fotos. Der Schlüssel kommt als
systemd-Credential `anthropic` (oder Datei in `SUPBOT_ANTHROPIC_KEY_FILE`). Ohne ihn
bleibt das schlichte Etikett. Etiketten gehören den Herstellern und liegen nur in
der Datenbank, nicht im Repo.

### Pillenbox mit NFC

Für eine Wochen-Pillenbox mit einem Fach pro Tag: auf jedes Fach kommt ein
NFC-Sticker (NTAG213, klein genug für den Deckel, nicht auf Metall). Auf den
Chip wird der Link des Fachs geschrieben, z. B. `https://…/box/mi`. Die Links
stehen unter **Einstellungen → Pillenbox**: in Chrome auf Android dort direkt
„Chip beschreiben“, sonst kopieren und mit einer App wie *NFC Tools* als URL
auf den Chip schreiben.

Hältst du das (entsperrte) Handy ans Fach, öffnet Android den Link im
Standardbrowser – egal welcher, ohne App. SupBot zeigt den Inhalt des Fachs und
**✓ Alles genommen** hakt den ganzen Tag ab (wie gewohnt mit Vorratsbuchung,
markiert mit 📳). Erwischst du das Fach von morgen, kommt eine Warnung; ist es
das von gestern (bis 3 Tage zurück), kannst du die Einnahme nachtragen. In
Browsern mit Web NFC (Chrome auf Android) gibt es auf der Heute-Seite zusätzlich
**Box scannen**.

### Telegram

| Eingabe | Wirkung |
|---|---|
| `/start` | verbindet den Chat |
| `/heute`, `/status` | Tagesplan mit Status |
| `/vorrat` | Reichweite aller Packungen |
| `/genommen` oder ein Codewort | hakt alles gerade Fällige ab |
| `/snooze` | 30 Minuten Ruhe |
| `/hilfe` | Übersicht |

Jede Erinnerung hat zwei Buttons: **✅ Alle genommen** und **⏰ Später (30 Min)**.
Einzelne Supplemente hakst du in der Weboberfläche ab. Im Chat steht pro Slot
immer nur eine offene Erinnerung: eine Wiederholung ersetzt die vorige, und ist
der Slot erledigt (Button, Codewort oder Web), wird die Nachricht zu
„✅ Morgens erledigt · 08:03 Uhr“.

**So funktioniert das Nachhaken:** Zur Slot-Zeit kommt die erste Nachricht.
Solange noch etwas offen ist, wiederholt der Bot sie alle `X` Minuten
(Standard 30), maximal `max_reminders`-mal pro Slot und Tag. Innerhalb der
Ruhezeit (Standard 22:30–06:30) wird nicht wiederholt; die erste Nachricht
eines Slots geht immer raus. Sobald du das Codewort schickst oder in der
Weboberfläche abhakst, ist Ruhe.

## 5. Vorratsrechnung

- **Tagesverbrauch** = Summe aller Planeinträge × (Anzahl Wochentage ÷ 7).
  Beispiel: 1 Kapsel Mo/Mi/Fr → 0,43 pro Tag.
- **Bestand** = Summe der Restmengen aller nicht leeren Packungen.
- **Reichweite** = Bestand ÷ Tagesverbrauch (abgerundet), **leer am** = heute + Reichweite.
- Jedes Abhaken bucht von der angebrochenen Packung ab; ist sie leer, läuft es
  automatisch in die nächste. Ein zurückgenommener Haken bucht wieder zurück.
- Fällt die Reichweite unter die Warnschwelle (Standard 10 Tage), schickt der
  Bot einmal täglich ab 9 Uhr eine Nachbestell-Erinnerung.

## 6. Wie die Zahl gelesen wird

Die Waage zeigt Leuchtbalken, keine Schrift. Texterkennung tut sich damit
schwer und liest die `0` gern als `9`. SupBot wertet deshalb zuerst die Balken
selbst aus:

1. Die hellsten Pixel im Ausschnitt sind die brennenden Segmente.
2. Zeilen- und Spaltenprojektion trennen die Ziffern voneinander.
3. Je Ziffer entscheiden sieben Fenster, welcher Balken leuchtet. Das Muster
   ergibt die Ziffer.
4. Das läuft mit einem Dutzend Helligkeitsschwellen. Was die Mehrheit
   übereinstimmend liest, gilt; uneindeutige Bilder liefern lieber nichts.

Wo der Punkt sitzt, verrät die Anzeige nicht zuverlässig. Aus `6330` können
6330, 633,0 oder 63,30 werden. Die Plausibilitätsgrenzen
(`SUPBOT_WEIGHT_MIN_KG`, `SUPBOT_WEIGHT_MAX_KG`) und der zuletzt gespeicherte
Wert entscheiden, welche Lesart übrig bleibt.

Erst wenn dieser Weg nichts hergibt, springt Tesseract ein, mit dem
mitgelieferten Modell `tessdata/ssd.traineddata` für Sieben-Segment-Anzeigen.
Bei einer Waage mit normaler Schrift statt Leuchtbalken gehört
`SUPBOT_TESSERACT_LANG=eng` in die `.env`.

## 7. Lokal testen

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt      # Windows: .venv\Scripts\pip
cp .env.example .env
.venv/bin/python -m app.main                   # http://127.0.0.1:8080
```

Ohne `SUPBOT_PASSWORD` läuft die Oberfläche ohne Login, ohne
`SUPBOT_TELEGRAM_TOKEN` startet der Bot nicht – für lokale Tests praktisch.

Tesseract ist nur der Rückfall und für die Waagen-Anzeige nicht nötig.
Wer ihn trotzdem haben will, unter Windows:

```powershell
winget install --id UB-Mannheim.TesseractOCR
```

Der Standardpfad `C:\Program Files\Tesseract-OCR\tesseract.exe` wird
automatisch gefunden.

### Tests

```bash
.venv/bin/pip install pytest
.venv/bin/python -m pytest -q tests
```

Die Tests nutzen eine leere Datenbank im Temp-Ordner. Telegram, Zentrale und
authgate sind dabei abgeschaltet.

## 8. Updates über Git

Auf dem Entwicklungsrechner:

```bash
git add -A && git commit -m "…" && git push
```

Auf dem VPS:

```bash
sudo bash /root/SupBot/deploy/update.sh
```

Das Skript macht `git pull`, spielt die Dateien nach `/opt/supbot` ein,
aktualisiert die Abhängigkeiten und startet den Dienst neu. `.env` und
`data/` bleiben unangetastet.

### Zugriff auf das private Repo

**Deploy-Key (empfohlen)** – ein Schlüssel, der nur dieses eine Repo lesen darf:

```bash
# auf dem VPS
ssh-keygen -t ed25519 -f ~/.ssh/supbot_deploy -N "" -C "supbot-vps"
cat ~/.ssh/supbot_deploy.pub
```

Den ausgegebenen Public Key auf GitHub eintragen unter
*Repo → Settings → Deploy keys → Add deploy key* (ohne Schreibrechte).
Danach auf dem VPS:

```bash
cat >> ~/.ssh/config <<'EOF'
Host github.com
    IdentityFile ~/.ssh/supbot_deploy
    IdentitiesOnly yes
EOF

git clone git@github.com:Fabian5231/SupBot.git /root/SupBot
```

**Alternative:** Repo auf öffentlich stellen (`gh repo edit Fabian5231/SupBot
--visibility public`), dann genügt die HTTPS-URL ohne Schlüssel. Achte dann
darauf, dass niemals eine `.env` committet wird – sie steht in `.gitignore`,
und in der Datenbank (`data/`, ebenfalls ignoriert) liegen deine Daten.

## 9. Betrieb

```bash
systemctl status supbot          # Status
systemctl restart supbot         # Neustart nach .env-Änderung
journalctl -u supbot -f          # Logs
```

**Backup:** es genügt `/opt/supbot/data/supbot.db`. Die Waagen-Fotos liegen
daneben in `data/images/` und lassen sich verlustfrei wegwerfen.

```bash
sqlite3 /opt/supbot/data/supbot.db ".backup '/root/supbot-$(date +%F).db'"
```

> Der Dienst muss mit **einem** Worker laufen (so im Unit-File hinterlegt),
> sonst würde der Telegram-Bot mehrfach pollen.

## Projektstruktur

```
app/
  config.py      .env-Auswertung und Einstellungen
  db.py          SQLite-Schema, Verbindung, Settings-Tabelle
  ki.py          Claude: Produkt suchen, Fotos ausmessen
  behaelter.py   Dosen im Vorrat: Fotos laden, Etikett abwickeln, speichern
  look.py        Form und Farben der Pillen
  services.py    Tagesplan, Abhaken, Vorrat, Reichweite, Verlauf
  weight.py      Tagesgewicht speichern, Statistik, Fotos aufräumen
  ocr.py         Sieben-Segment-Decoder plus Tesseract als Rückfall
  telegram.py    Bot: Polling, Erinnerungsschleife, Befehle, Buttons
  main.py        FastAPI-Routen, Login, Task-Start
  templates/     Jinja2-Seiten
  static/
    app.js                 Abhaken, Toast, Konfetti; lädt das 3D-Modul bei Bedarf
    pillen.js              Schale, Dosen, Vorschau und Pillen-Bilder (three.js)
    pillen-vendor.min.js   three.js + cannon-es, gebaut mit tools/3d/
    style.css, theme.js    Gestaltung wie Essen und Uhr & Ring, Hell/Dunkel
tests/           pytest
tools/3d/        Bauanleitung für pillen-vendor.min.js
tessdata/
  ssd.traineddata      Tesseract-Modell für Sieben-Segment-Anzeigen
deploy/
  install.sh           Installationsskript für den VPS
  update.sh            git pull + Neuinstallation
  VPS-DEPLOY.md        Runbook fuer einen Agenten (Port, nginx, certbot)
  supbot.service       systemd-Unit
  nginx.conf.example   Reverse-Proxy-Vorlage
```
