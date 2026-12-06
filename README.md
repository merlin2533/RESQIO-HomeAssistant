<div align="center">

<img src="https://raw.githubusercontent.com/merlin2533/RESQIO-HomeAssistant/main/custom_components/resqio/brand/icon@2x.png" alt="RESQIO" width="140">

# RESQIO Home Assistant Integration

**Alarm, Fahrzeugstatus und mehr aus Ihrer Feuerwehr direkt in Home Assistant.**

[![Release](https://img.shields.io/github/v/release/merlin2533/RESQIO-HomeAssistant?label=Release)](https://github.com/merlin2533/RESQIO-HomeAssistant/releases)
[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5?logo=homeassistantcommunitystore&logoColor=white)](https://hacs.xyz)
[![Lizenz Apache-2.0](https://img.shields.io/badge/Lizenz-Apache--2.0-blue)](LICENSE)
[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20me%20a%20coffee-unterst%C3%BCtzen-FFDD00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/merlin2533)

[![In HACS öffnen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=merlin2533&repository=RESQIO-HomeAssistant&category=integration)

</div>

---

**Inhalt:** [Schnellstart](#schnellstart) · [Anwendungsfälle](#anwendungsfälle) · [Installation](#installation-über-hacs) · [Einrichtung](#einrichtung-mit-kopplungscode) · [Was Sie sehen](#was-sie-sehen) · [Blueprints](#blueprints) · [Datenschutz](#datenschutz) · [Hilfe](#hilfe) · [Kontakt](#kontakt)

## Schnellstart

1. **Installieren:** Der Knopf *In HACS öffnen* oben lädt die Integration. Danach Home Assistant neu starten.
2. **Zugang anlegen:** Ihr RESQIO-Administrator legt unter *Enterprise → Home Assistant* einen Zugang an und erzeugt einen **Kopplungscode**.
3. **Koppeln:** *Einstellungen → Geräte & Dienste → Integration hinzufügen → RESQIO*. Adresse Ihres RESQIO-Servers und Code eintragen.
4. **Nutzen:** Alarm, Fahrzeuge und Kalender erscheinen als Entitäten. Fertige Automationen finden Sie unter [Blueprints](#blueprints).

Mehr müssen Sie nicht eintragen: Broker, Port, Verschlüsselung und die freigegebenen Feuerwehren holt die Integration selbst von RESQIO.

## Was ist das?

Die Integration zeigt in Home Assistant, was in Ihrer Feuerwehr gerade los ist: **Alarm mit Stichwort und Uhrzeit**, Fahrzeugstatus (auch ohne Alarm), offene Wartungen und Mängel, Veranstaltungen und Übungen als Kalender, Fahrzeugreservierungen, überfällige Fristen und die Kameras des Alarmmonitors. Daraus bauen Sie Automationen, Ansagen und Dashboards.

Die Integration **liest** und ändert nichts in RESQIO. Einzige Ausnahme ist der Dienst `resqio.create_alarm`: Er legt auf Ihren Wunsch, und nur wenn Sie ihn in RESQIO ausdrücklich freigeben, einen Einsatz an (siehe [Alarm aus Home Assistant auslösen](#alarm-aus-home-assistant-auslösen)).

## Anwendungsfälle

### Im Feuerwehrhaus

| Was passiert | Wie |
|---|---|
| **Fahrzeugtore öffnen bei Alarm**, pro Fahrzeug | Blueprint *Gerätehaus-Tor pro Fahrzeug öffnen*: Es öffnet nur das Tor des Fahrzeugs, das ausrückt. Alternativ öffnen alle Tore bei jedem Alarm. |
| **Licht an über KNX** | Blueprint *Licht über KNX bei Alarm*: schaltet KNX-Lichter oder Gruppenadressen über die KNX-Integration von Home Assistant. |
| **Ansage mit Einsatzstichwort** | Blueprint *Ansage mit Stichwort*: Ein Lautsprecher nennt das Stichwort. |
| **Anzeige im Dashboard** | Beispielkarte `lovelace/resqio-alarm-card.yaml`: Alarm, Stichwort, Einsatzort und Fahrzeugstatus auf einem Wandtablet. |
| **Hinweis bei Wartung und Mängeln** | Die Anzahl offener Wartungen und Mängel steht als Sensor bereit, zum Beispiel für eine Benachrichtigung oder eine Ampel im Hausflur. |

### Zu Hause

- **Licht oder Ansage bei einem Alarm Ihrer Feuerwehr**, zum Beispiel das Flurlicht oder eine Durchsage, damit Sie den Alarm sicher bemerken.
- Hinweis: Eine **persönliche Anbindung** (nur Ihr eigener Alarm) folgt später. Derzeit erhalten Sie den Zugang **pro Feuerwehr**. Sie sehen also die Alarme der freigegebenen Feuerwehr.

## Das brauchen Sie

- Home Assistant 2024.11 oder neuer
- Einen RESQIO-Zugang für Ihre Feuerwehr. Ihr Administrator legt ihn in RESQIO unter **Enterprise → Home Assistant** an und bestimmt dort, welche Daten Sie sehen.

## Installation über HACS

HACS ist der Store für zusätzliche Integrationen in Home Assistant. Ist HACS bei Ihnen noch nicht installiert, finden Sie die Anleitung auf [hacs.xyz](https://hacs.xyz/docs/use/download/download/).

**Schnellweg:** Der Knopf oben öffnet die Integration direkt in Ihrem HACS.

**Oder von Hand:**

1. In Home Assistant **HACS** öffnen.
2. Oben rechts auf die drei Punkte → **Benutzerdefinierte Repositories**.
3. Als Adresse `https://github.com/merlin2533/RESQIO-HomeAssistant` eintragen, als Kategorie **Integration** wählen, auf **Hinzufügen** klicken.
4. **RESQIO** in HACS suchen und auf **Herunterladen** klicken.
5. Home Assistant **neu starten** (*Einstellungen → System → Neu starten*).

**Ohne HACS:** Den Ordner `custom_components/resqio` aus diesem Repository in den Ordner `custom_components` Ihrer Home-Assistant-Installation kopieren und neu starten.

## Einrichtung mit Kopplungscode

1. In RESQIO unter **Enterprise → Home Assistant** den Zugang öffnen und **Zugang koppeln** wählen. Es erscheint ein Code, der 10 Minuten gültig ist.
2. In Home Assistant: **Einstellungen → Geräte & Dienste → Integration hinzufügen → RESQIO**.
3. Adresse Ihres RESQIO-Servers und den Code eintragen. Fertig.

Der Code funktioniert nur einmal. Wenn etwas schiefgeht, erzeugen Sie in RESQIO einfach einen neuen.

Haben Sie mehrere Feuerwehren freigegeben, erscheint für jede ein eigenes Gerät.

**Nur bestimmte Feuerwehren verwenden (optional):** Unter *Geräte & Dienste → RESQIO → Konfigurieren* wählen Sie aus den freigegebenen Feuerwehren eine Auswahl. Standard und leere Auswahl bedeuten: alle. Abgewählte Feuerwehren werden nicht mehr abonniert und nicht mehr angelegt; ihre Geräte lassen sich danach löschen. Eine Feuerwehr, die der Server nicht freigegeben hat, kann hier nie dazukommen.

**Neu koppeln:** Hat Ihr Administrator den Zugang gesperrt oder erneuert, meldet Home Assistant das als Reparaturhinweis. Dort geben Sie einen neuen Code ein. Auch nach einer geänderten Freigabe können Sie jederzeit neu koppeln: *Geräte & Dienste → RESQIO → ⋮ → Neu konfigurieren*.

## Verbindung und Zuverlässigkeit

- **Werte bleiben bei Unterbrechungen stehen.** Bricht die Verbindung ab, behalten die Entitäten ihren letzten Wert. Ob die Verbindung steht, zeigt der Sensor *Verbindung*. Dadurch lösen Automationen nach einem Verbindungsabbruch nicht erneut aus, und ein Alarm, der während einer kurzen Unterbrechung beginnt, wird beim Wiederverbinden nachgeliefert. Was RESQIO beim Wiederverbinden nicht mehr meldet, wird nach 30 Sekunden verworfen. **Nach einem langen Ausfall** (mehr als 10 Minuten ohne Verbindung) gilt kein Alarm mehr als aktiv: „Alarm aktiv“ und „Alarmiert“ springen auf aus, damit Licht und Tore nicht dauerhaft im Alarmzustand bleiben.
- **Zeitangaben ohne Zeitzone** (z. B. von älteren RESQIO-Versionen) werden als UTC gelesen; aktuelle Versionen senden die Zone mit.
- **Heartbeat:** *Bridge online* ist „an“, solange RESQIO seinen Heartbeat sendet (höchstens 2 Minuten alt, nach der Empfangszeit in Home Assistant) und die Verbindung steht, sonst „aus“. Eine fehlerhafte Uhr des Servers spielt keine Rolle.

- **Push statt Abfragen:** Die Integration hält eine ausgehende MQTT-Verbindung zum RESQIO-Server. Ein Alarm kommt sofort an. Home Assistant muss dafür nicht von außen erreichbar sein.
- **Kurze Unterbrechungen gehen nicht verloren:** Die Verbindung nutzt eine persistente Sitzung. Fällt das Netz für bis zu 2 Minuten aus, liefert der Server verpasste Alarmmeldungen nach. Nach einem Neustart von Home Assistant oder längerem Ausfall werden nachgelieferte Alarme bewusst **nicht** mehr als neuer Alarm behandelt. So öffnet sich kein Tor wegen eines Alarms von gestern.
- **Gesperrte MQTT-Ports:** Blockiert Ihr Netz die Ports 1883 und 8883, kann der RESQIO-Server MQTT über **WebSockets** auf dem normalen HTTPS-Port anbieten (`broker_transport: websockets`, Pfad `ws_path`). Die Integration übernimmt das bei Kopplung und manueller Einrichtung aus der Serverantwort.
- **Ausfall bemerken:** Ist der Server länger als 10 Minuten nicht erreichbar, zeigt Home Assistant einen Reparaturhinweis an. Der Sensor *Verbindung* zeigt den aktuellen Stand und eignet sich für eine Benachrichtigung.

## Was Sie sehen

Ihr Administrator wählt in RESQIO, welche Daten gesendet werden. Nicht freigegebene Daten tauchen in Home Assistant gar nicht erst auf.

| Bereich | Beispiele |
|---|---|
| Alarm | Alarm aktiv, Stichwort, Alarmzeit, Kategorie, **letzter Alarm** (bleibt bis zum nächsten stehen) |
| Einsatz | Einsatzort, Position auf der Karte, Alarmtext |
| Fahrzeuge | **Je Fahrzeug ein eigenes Gerät** mit Dauerstatus (FMS) und Reservierungskalender, **alarmierte Fahrzeuge**, Anzahl ausgerückt |
| Personal | nur Zahlen: Zusagen, Absagen, anwesend, dazu wie viele der Zugesagten Zugführer, Gruppenführer, Maschinisten und Atemschutzgeräteträger sind |
| Wartung und Mängel | Gesamtzahl offener Wartungen, Anzahl offener Mängel (nach Kategorie und Schweregrad) |
| Veranstaltungen und Übungen | Kalender *Veranstaltungen*, Kalender *Übungen und BSW* (inklusive geplanter Brandsicherheitswachen) und der Sammelkalender **Alle Termine** (Veranstaltungen, Übungen, Reservierungen). Übungen erscheinen nur, wenn der Administrator sie für alle Zugänge der Wehr freigegeben hat. |
| Fristen | Nur Zahlen: überfällige Wartungen, in 30 Tagen fällige Wartungen, offene Rückrufe, überfällige Ausleihen |
| Fahrzeugstärke | *Fahrzeuge einsatzbereit / im Einsatz / nicht einsatzbereit* (aus dem FMS-Status der Fahrzeuge; ohne Status gilt ein Fahrzeug als einsatzbereit) |
| Termine | *Nächster Termin*, *Nächste Übung* (Zeitpunkt), *Termine heute*; *Alarm seit* (Minuten seit dem Alarm) |
| Statistik | Einsätze, Übungen und Brandsicherheitswachen dieses Jahr (nur Zahlen) |
| Kameras | Die im RESQIO-Alarmmonitor eingerichteten Kameras (MJPEG und HLS) als Kamera-Entitäten. Standardmäßig **aus**: Die Stream-Adresse kann Zugangsdaten enthalten, der Administrator muss die Gruppe ausdrücklich freigeben. |
| Reservierungen | Kalender je Fahrzeug und für die ganze Wehr |
| Weiteres | Pegelstände, Neuigkeiten, Straßensperren, kommende Veranstaltungen (diese Sensoren sind zunächst **deaktiviert**; aktivieren Sie sie bei Bedarf unter *Geräte & Dienste → RESQIO → Entitäten*) |
| Diagnose | *Verbindung* (Home Assistant ↔ RESQIO), *Letzte Nachricht*, *Wiederverbindungen* (deaktiviert) |

## Blueprints

Blueprints sind fertige Automationen. Sie werden **nicht automatisch** installiert. Mit einem Klick importieren Sie die gewünschten in Ihr Home Assistant:

| Blueprint | Import |
|---|---|
| Gerätehaus-Tor pro Fahrzeug öffnen | [![Importieren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://raw.githubusercontent.com/merlin2533/RESQIO-HomeAssistant/main/blueprints/automation/resqio/geraetehaus_tor_pro_fahrzeug.yaml) |
| Tor öffnen, wenn das Fahrzeug alarmiert wird (je Fahrzeug) | [![Importieren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://raw.githubusercontent.com/merlin2533/RESQIO-HomeAssistant/main/blueprints/automation/resqio/tor_oeffnen_wenn_fahrzeug_alarmiert.yaml) |
| Alarmierte Fahrzeuge melden („es wurde gerade alarmiert: welche Fahrzeuge“) | [![Importieren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://raw.githubusercontent.com/merlin2533/RESQIO-HomeAssistant/main/blueprints/automation/resqio/alarmierte_fahrzeuge_melden.yaml) |
| Tor öffnen bei Alarm | [![Importieren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://raw.githubusercontent.com/merlin2533/RESQIO-HomeAssistant/main/blueprints/automation/resqio/tor_oeffnen_bei_alarm.yaml) |
| Gerätehaus-Licht bei Alarm | [![Importieren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://raw.githubusercontent.com/merlin2533/RESQIO-HomeAssistant/main/blueprints/automation/resqio/geraetehaus_licht_bei_alarm.yaml) |
| Licht über KNX bei Alarm | [![Importieren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://raw.githubusercontent.com/merlin2533/RESQIO-HomeAssistant/main/blueprints/automation/resqio/licht_ueber_knx_bei_alarm.yaml) |
| Benachrichtigung bei Alarm (Handy, mit Stichwort-Filter) | [![Importieren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://raw.githubusercontent.com/merlin2533/RESQIO-HomeAssistant/main/blueprints/automation/resqio/alarm_benachrichtigung.yaml) |
| Nach dem Einsatz aufräumen (Licht aus, Tore zu) | [![Importieren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://raw.githubusercontent.com/merlin2533/RESQIO-HomeAssistant/main/blueprints/automation/resqio/einsatzende_aufraeumen.yaml) |
| Fahrzeug ist zurück (Tor schließen, Licht aus) | [![Importieren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://raw.githubusercontent.com/merlin2533/RESQIO-HomeAssistant/main/blueprints/automation/resqio/fahrzeug_zurueck.yaml) |
| Erinnerung an Übung oder Termin | [![Importieren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://raw.githubusercontent.com/merlin2533/RESQIO-HomeAssistant/main/blueprints/automation/resqio/uebung_erinnerung.yaml) |
| Zu wenige Zusagen nach Alarm (Mindeststärke) | [![Importieren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://raw.githubusercontent.com/merlin2533/RESQIO-HomeAssistant/main/blueprints/automation/resqio/mindeststaerke_zusagen.yaml) |
| Kritischer Mangel gemeldet | [![Importieren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://raw.githubusercontent.com/merlin2533/RESQIO-HomeAssistant/main/blueprints/automation/resqio/mangel_kritisch_benachrichtigung.yaml) |
| Pegel über Schwelle | [![Importieren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://raw.githubusercontent.com/merlin2533/RESQIO-HomeAssistant/main/blueprints/automation/resqio/pegel_schwelle.yaml) |
| Ansage mit Stichwort | [![Importieren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://raw.githubusercontent.com/merlin2533/RESQIO-HomeAssistant/main/blueprints/automation/resqio/ansage_mit_stichwort.yaml) |
| Alarm auslösen (Alarm in RESQIO anlegen) | [![Importieren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://raw.githubusercontent.com/merlin2533/RESQIO-HomeAssistant/main/blueprints/automation/resqio/alarm_ausloesen.yaml) |
| Alarm von Hand mit freiem Stichwort und Text (Skript) | [![Importieren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://raw.githubusercontent.com/merlin2533/RESQIO-HomeAssistant/main/blueprints/script/resqio/alarm_eingeben.yaml) |

Nach dem Import finden Sie sie unter **Einstellungen → Automatisierungen & Szenen → Blueprints**.

**Hinweis zu KNX:** Home Assistant steuert Ihre KNX-Anlage über die KNX-Integration von Home Assistant. Diese müssen Sie dort einrichten. RESQIO spricht nicht selbst mit KNX.

Eine Beispielkarte für Ihr Dashboard liegt in `lovelace/resqio-alarm-card.yaml`.

## Alarm aus Home Assistant auslösen

Mit dem Dienst `resqio.create_alarm` legt eine Automation in RESQIO einen Einsatz (Alarm) an, zum Beispiel wenn ein Rauchmelder im Gerätehaus auslöst oder ein Funktaster gedrückt wird. Den fertigen Ablauf gibt es als Blueprint **Alarm auslösen**.

**Voraussetzungen in RESQIO** (beides muss eingestellt sein, sonst lehnt RESQIO den Alarm ab):

1. Unter **Enterprise → Home Assistant** beim Zugang **„Darf Alarme anlegen“** einstellen.
2. Für die Wehr **„Alarmierung aus Home Assistant“** einschalten. Dort legen Sie auch das Standard-Stichwort und den Standardtext fest.

**Nur über eine gesicherte Verbindung:** Der Dienst sendet den Alarm ausschließlich an eine `https://`-Adresse (mit geprüftem Zertifikat). Ist die RESQIO-Adresse der Integration `http://`, verweigert der Dienst das Senden, auch im Heimnetz. Ausnahme ist RESQIO auf demselben Rechner (`http://localhost` bzw. `127.0.0.1`); laufen Home Assistant oder RESQIO in Docker, zählt das nicht als derselbe Rechner. RESQIO selbst lehnt einen Alarm über `http://` ebenfalls ab. Das Zertifikat muss gültig sein; ein selbstsigniertes Zertifikat führt zu „Server nicht erreichbar“. Dasselbe gilt für die Einrichtung: Kopplung mit Code und Einrichtung mit Benutzername und Passwort gehen nur an eine `https://`-Adresse (oder RESQIO auf demselben Rechner); RESQIO lehnt beides über `http://` ebenfalls ab. Bereits eingerichtete Einträge mit `http://`-Adresse empfangen weiter Daten über MQTT, für **Neu konfigurieren** und den Alarm-Dienst muss die Adresse aber auf `https://` umgestellt werden. Grund: Die Zugangsdaten gelten auch für den MQTT-Broker und dürfen nicht im Klartext übertragen werden.

**Felder** (alle optional):

| Feld | Bedeutung |
|---|---|
| `department` | Wehr-Kürzel. Nur nötig, wenn der Zugang mehrere Wehren hat; bei genau einer Wehr wird sie automatisch verwendet. Das gilt auch, wenn Sie in den Optionen der Integration die Wehren auf genau eine eingeschränkt haben. Eine dort abgewählte Wehr lehnt der Dienst ab. |
| `keyword` | Stichwort (höchstens 100 Zeichen). Leer: Standard-Stichwort der Wehr. |
| `text` | Meldetext (höchstens 1000 Zeichen). Leer: Standardtext der Wehr. |
| `location` | Einsatzort (höchstens 255 Zeichen). |
| `request_id` | Schlüssel gegen Doppelauslösung (höchstens 100 Zeichen). Ohne Angabe sendet die Integration die ID des Dienstaufrufs, damit Wiederholungen desselben Aufrufs nicht doppeln. **Muss je Auslösung eindeutig sein:** RESQIO sperrt einen verwendeten Wert bis zum Ende des Tages (UTC); ein fester Wert (etwa `test`) verhindert also für den Rest des Tages alle weiteren Alarme. |
| `config_entry_id` | Nur nötig, wenn mehrere RESQIO-Einträge eingerichtet sind. |

Der Dienst gibt `mission_id` und `action` zurück (`created` für einen neuen Einsatz, `already_exists`, wenn es ihn für diese `request_id` schon gab). Die `mission_id` kann leer sein, solange die Erstauslösung noch läuft.

Bleibt die Antwort von RESQIO nach dem Absenden aus (Zeitüberschreitung, Abbruch), meldet der Dienst „Ergebnis unbekannt“: Der Einsatz wurde möglicherweise angelegt, bitte in RESQIO prüfen. „Server nicht erreichbar“ erscheint nur, wenn gar keine Verbindung zustande kam. Lehnt RESQIO die Zugangsdaten ab, startet die Integration die Neukopplung.

```yaml
automation:
  - alias: Rauchmelder im Gerätehaus alarmiert RESQIO
    triggers:
      - trigger: state
        entity_id: binary_sensor.rauchmelder_geraetehaus
        to: "on"
    actions:
      - action: resqio.create_alarm
        data:
          keyword: Brandmeldeanlage
          text: Rauchmelder im Gerätehaus hat ausgelöst
          location: Hauptstraße 1, Musterstadt
          request_id: "rauchmelder-{{ now().strftime('%Y%m%d%H%M%S') }}"
        response_variable: ergebnis
      - action: persistent_notification.create
        data:
          message: "Einsatz {{ ergebnis.mission_id }} ({{ ergebnis.action }})"
```

### Stichwort und Text frei eingeben (Skript)

Stichwort, Meldetext und Einsatzort sind frei wählbar; RESQIO schreibt keine Liste vor. Begrenzt sind nur die Länge, die freigegebene Wehr und die Zahl der Alarme je Stunde (in RESQIO je Wehr einstellbar). Wer den Alarm von Hand auslösen und dabei Stichwort und Text eintippen will, nimmt am besten ein **Skript mit Eingabefeldern**:

- Fertig als Blueprint: **Alarm von Hand mit freiem Stichwort und Text** (Tabelle oben). Nach dem Import unter *Einstellungen → Automationen & Szenen → Skripte → Skript erstellen → aus Blueprint* das Wehr-Kürzel eintragen und speichern.
- Oder von Hand: unter *Skripte → Skript erstellen → ⋮ → In YAML bearbeiten* einfügen:

```yaml
alias: RESQIO Alarm auslösen
mode: single
fields:
  stichwort:
    name: Stichwort
    required: false
    selector:
      text:
  meldetext:
    name: Meldetext
    required: false
    selector:
      text:
        multiline: true
sequence:
  - action: resqio.create_alarm
    data:
      department: hauptwache
      keyword: "{{ stichwort | default('', true) }}"
      text: "{{ meldetext | default('', true) }}"
```

`hauptwache` durch das Kürzel der eigenen Wehr ersetzen (steht in RESQIO unter *Enterprise → Home Assistant*, „Kürzel in Home Assistant“). Beim Ausführen des Skripts fragt Home Assistant nach Stichwort und Text (in aktuellen Versionen auch im Infodialog, z. B. über eine Dashboard-Kachel mit „Weitere Infos“). Leere Felder ersetzt RESQIO durch die Standardwerte der Wehr.

**Achtung, Schleifengefahr:** Lösen Sie **niemals** auf RESQIO-Entitäten oder -Ereignisse aus (Alarm-Sensor, `event.resqio_*`). Jeder angelegte Alarm würde sonst wieder einen neuen Alarm auslösen. Der Blueprint verwirft Auslöser aus der Integration zwar, verlassen Sie sich bei eigenen Automationen aber nicht darauf.

Der Blueprint **Alarm auslösen** bildet je Auslösung eine eindeutige `request_id` und sperrt sich nach dem Alarm für die einstellbare **Sperrzeit** (Standard 5 Minuten, `mode: single` mit anschließender Pause): weitere Auslöser in dieser Zeit werden ignoriert. Das schützt zuverlässiger vor Mehrfachalarmen als ein fester Zeitraster-Schlüssel, der an den Rasterkanten doppeln könnte.

**Achtung:** Dieser Dienst löst einen echten Einsatz aus. Testen Sie ihn zuerst mit einem Test-Stichwort und prüfen Sie Auslöser und Bedingungen sorgfältig.

## Datenschutz

- **Personenbezogene Felder werden nicht übertragen.** Beim Personal gibt es nur Zahlen, Reservierungen zeigen nur den Zeitraum.
- Freitexte wie Titel, Kurztext, Einsatzort und Alarmtext **können Namen enthalten**. Diese Bereiche sind deshalb standardmäßig aus und müssen von Ihrem Administrator ausdrücklich freigegeben werden.
- Alarmdaten verschwinden standardmäßig **2 Stunden nach der letzten (Nach-)Alarmierung** aus den Entitäten, bei Einsatzende früher. Die Frist ist in RESQIO einstellbar. **Der Verlauf von Home Assistant (Recorder) behält die Zustände** (Stichwort, Einsatzort, Alarmtext) standardmäßig 10 Tage. Lange Texte und Listen (Alarmtext-Volltext, Meldungen, Termine) werden nicht mitgespeichert; wollen Sie auch die Zustände nicht aufbewahren, schließen Sie die Entitäten in der Konfiguration des Recorders aus (`recorder: exclude`).
- Nutzen Sie Home Assistant Cloud (Nabu Casa) oder andere Cloud-Dienste, können die Daten darüber zu Dritten gelangen.
- Ihr Administrator kann den Zugang in RESQIO jederzeit sperren oder neu koppeln. Geben Sie ein Gerät ab oder verkaufen es, lassen Sie den Zugang sperren.

## Updates

Neue Versionen erscheinen automatisch als **Release** in diesem Repository (jede Änderung am Code zählt die Versionsnummer hoch). HACS meldet sie selbst: Sie klicken auf **Aktualisieren** und starten Home Assistant danach neu.

## Hilfe

- **Verbindung klappt nicht:** Stimmen Adresse und Code? Ist der Server aus Ihrem Netz erreichbar? Im Zweifel in RESQIO einen neuen Code erzeugen.
- **Zugang abgelehnt:** Ihr Administrator hat ihn eventuell gesperrt oder erneuert. Home Assistant bietet dann **Neu koppeln** an (neuer Code).
- **Es fehlen Angaben:** Der Administrator muss den jeweiligen Bereich in RESQIO freigeben. Danach hilft *Neu konfigurieren*.
- **Kamera zeigt kein Bild:** Home Assistant muss die Stream-Adresse selbst erreichen können (gleiches Netz wie die Kamera). HLS-Kameras brauchen die Home-Assistant-Integration *Stream*.
- **Entität fehlt:** Entitäten entstehen erst, wenn RESQIO die Daten sendet. Ein Kalender ohne Termine oder eine Kamera ohne Freigabe taucht nicht auf. Der Administrator prüft in RESQIO die Datengruppen des Zugangs.
- **Nach einem Update fehlen Entitäten:** Home Assistant nach dem Update neu starten, dann *Neu konfigurieren* wählen.
- **Weiterhin Probleme:** *Geräte & Dienste → RESQIO → Diagnosedaten herunterladen* und an Ihren Administrator weitergeben. Zugangsdaten sind darin entfernt. Fehler melden Sie unter [Issues](https://github.com/merlin2533/RESQIO-HomeAssistant/issues).

## Kontakt

Fragen zur Integration oder zum Zugang: [kontakt@resqio.de](mailto:kontakt@resqio.de). Fehler melden Sie am besten unter [Issues](https://github.com/merlin2533/RESQIO-HomeAssistant/issues).

## Lizenz

Apache License 2.0 (siehe `LICENSE`). Die Integration darf frei genutzt und verändert werden. Bei jeder Weitergabe müssen die Lizenz und der Hinweis auf **RESQIO** (Datei `NOTICE`) erhalten bleiben.

## Unterstützen

Die Integration ist kostenlos. Wenn sie Ihnen hilft und Sie die Weiterentwicklung unterstützen möchten, freue ich mich über einen Kaffee:

[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20me%20a%20coffee-unterst%C3%BCtzen-FFDD00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/merlin2533)
