# eufy-rtsp-bridge

[English version](README.md)

RTSP und WebRTC für Eufy-Kameras, die nur P2P können, zum Beispiel Akkukameras und Türklingeln.
Eine einzelne Python-Datei ohne Fremdbibliotheken, eingebunden als `exec`-Quelle von [go2rtc](https://github.com/AlexxIT/go2rtc).

- **Startet bei Bedarf.** Die Kamera wacht auf, sobald jemand zuschaut.
- **Stoppt von selbst.** Die Kamera wird freigegeben, wenn der letzte Zuschauer geht.
- **Ein Stream für alle.** Mehrere Zuschauer teilen sich die Verbindung zur Kamera.
- **Akkuschutz.** Ein vergessener Zuschauer wird nach 5 Minuten getrennt.

## Was sie nicht kann

- Sie macht die Kameras nicht schneller. Eine schlafende Kamera muss weiterhin geweckt werden, und ob die P2P-Verbindung lokal oder über Eufys Server läuft, entscheidet Eufy.
- Sie ist nicht für Daueraufzeichnung gedacht. Das würde den Akku schnell leeren.
- Wenn deine Kamera selbst RTSP kann, nimm das.

## Voraussetzungen

- [eufy-security-ws](https://github.com/bropat/eufy-security-ws), bereits mit deinen Kameras verbunden. In Home Assistant ist das die App *eufy-security-ws*.
- go2rtc 1.10.0 (damit getestet), zum Beispiel aus der Integration [WebRTC Camera](https://github.com/AlexxIT/WebRTC).
- Python 3.9 oder neuer dort, wo go2rtc läuft.

## Installation (Home Assistant mit WebRTC Camera)

1. Dateien holen, auf einem der beiden Wege:
   - **Marketplace** (in aktuellen Home-Assistant-Versionen enthalten): *Einstellungen > Marketplace*, dort oben rechts das Hinzufügen per Link wählen, `behrensmarius/eufy-rtsp-bridge` eintragen und installieren.
   - **Von Hand:** den Ordner `custom_components/eufy_rtsp_bridge` nach `/config/custom_components/` kopieren.
2. In `/config/go2rtc.yaml` je Kamera einen Stream eintragen, mit der Seriennummer deiner Kamera:

   ```yaml
   streams:
     eufy_klingel: exec:python3 /config/custom_components/eufy_rtsp_bridge/bridge.py T8210XXXXXXXXXXX#killsignal=15#killtimeout=5
   ```

   `killsignal=15` sorgt dafür, dass das Skript die Kamera sauber freigibt. Bitte beibehalten.
3. go2rtc oder Home Assistant neu starten.

Läuft eufy-security-ws auf einem anderen Gerät, ergänze `--host` und `--port` nach der Seriennummer.

Der Aufbau als Integration dient nur dazu, dass Home Assistant die Dateien installieren und aktualisieren kann. Unter *Geräte & Dienste* gibt es nichts einzurichten.

## Aktualisierungen

Neue Versionen erscheinen in Home Assistant wie jedes andere Update. Schon der nächste Stream nutzt die neue Version. Schlägt Home Assistant trotzdem einen Neustart vor: Dieses Skript braucht ihn nicht.

## Benutzung

RTSP, zum Beispiel in VLC:

```
rtsp://BENUTZER:PASSWORT@DEIN-HOST:8554/eufy_klingel
```

Dashboard in Home Assistant:

```yaml
type: custom:webrtc-camera
url: eufy_klingel
```

Sobald das Dashboard geöffnet wird, startet die Kamera.

## Optionen und Fehlersuche

Alle Optionen, Messwerte und Hinweise zur Fehlersuche stehen in der [englischen Fassung](README.md#options).

## Sicherheit

- Vergib in `go2rtc.yaml` Benutzername und Passwort für `rtsp` und `api`.
- eufy-security-ws hat keine eigene Anmeldung. Port 3000 nicht für fremde Netze öffnen.

## Lizenz

MIT. Keine Verbindung zu Eufy oder Anker.
