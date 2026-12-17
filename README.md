# Spurwerk

Spurwerk ist ein Mehrspur-Editor für Windows. Du kannst Mikrofon oder Keyboard aufnehmen, Clips schneiden und Gesang auf ein Instrumental abstimmen. Der Automix kann eine separate Originalstimme als Melodie- und Klangvorlage verwenden.

## Download

Lade **Spurwerk-Setup.exe** für Windows x64 herunter. Der Installer richtet Spurwerk für dein Windows-Konto ein und legt auf Wunsch eine Desktop-Verknüpfung an. Als portable Ausgabe steht **Spurwerk.exe** bereit. Beide enthalten Python, FFmpeg und die Audio-Laufzeit. [Windows-Installer](https://github.com/Hawk3388/Spurwerk/releases/latest/download/Spurwerk-Setup.exe) · [Alle Downloads](https://github.com/Hawk3388/Spurwerk/releases/latest)

Öffne **Datei → Einstellungen** oder mit **Strg+,**. Über **Nach Updates suchen** prüfst du die aktuelle stabile GitHub-Version. **Update installieren** lädt das Setup, vergleicht Größe und SHA-256-Prüfsumme und startet Spurwerk nach der Installation neu. Bei offenen Änderungen kannst du vorher speichern oder abbrechen. Auch aus der portablen Ausgabe startet das Update eine Installation für dein Windows-Konto.

Über **Projekt öffnen** (Strg+O) lädst du Audacity-Projekte (`.aup4`, `.aup3`, `.aup`) oder eigene `.songstudio`-Projekte. **Instrumental laden** fügt eine Audiodatei als Beat hinzu. Beim Exportieren als WAV oder MP3 verarbeitet Spurwerk die erkannten Gesangstakes. [Schnellstart und Tastenkürzel](Schnellstart.txt)

## Bass und Melodie schreiben

Wähle auf der Startseite **Notenspur erstellen** oder im Projekt **+ Spur → Bass-Spur hinzufügen** oder **Melodiespur hinzufügen**. In der Piano-Roll läuft die Zeit nach rechts. Je höher ein Balken liegt, desto höher klingt der Ton.

- Klicke links auf eine Taste zum Vorhören. Klicke ins Raster für eine Note oder ziehe für einen längeren Ton. Mehrere Töne übereinander ergeben einen Akkord.
- Ziehe einen Balken zum Verschieben oder seinen rechten Rand für die Länge. Rechtsklick löscht. Mit Umschalt+Klick wählst du mehrere Noten, mit Strg+D wiederholst du die Auswahl direkt dahinter.
- Die Leertaste spielt alle hörbaren Spuren zusammen. Ziehe oben auf der Taktleiste einen Bereich auf und aktiviere **Loop** mit **L**. Mit **Alle Spuren** kehrst du zur Übersicht zurück. Ein Klick in die Notenspur öffnet sie wieder.

Pro Spur stehen Bass, E-Piano, Pluck und Fläche zur Wahl. Alle Notenspuren verwenden denselben 4/4-Takt und starten bei 120 BPM. Stelle das Tempo passend zu deinem Beat ein. Aufnahmen und importierte Audiodateien behalten ihre Position und Geschwindigkeit. Speichere als `.songstudio`, damit die Noten bearbeitbar bleiben. Projekte mit Notenspuren benötigen mindestens Spurwerk 0.4.0. WAV und MP3 enthalten den fertigen Mix.

## Stimme und Effekte

Beim Laden oder Aufnehmen von Gesang passt Spurwerk den Pegel jedes Takes an die gleichzeitig spielende Musik an. Die Originalaufnahme bleibt erhalten. **Auto-Pegel · Korrektur** regelt die Lautstärke relativ zum automatischen Vorschlag. Über **Stimme → Mehr → Pegel zur Musik** kannst du den Abgleich ausschalten.

Wähle die Gesangsspur und starte unter **Stimme** mit **Natürlich**. Unter **Mehr** findest du die Tonart, die Melodievorlage und weitere Klangregler. Markiere einen Refrain und aktiviere **Loop** mit **L**. Der Regler **Original / Auto-Tune** oben macht die Bearbeitung beim Abspielen hörbar. Er verändert den Export nicht. Für den vollständig gemasterten Referenz-Automix wähle **Datei → Exportklang vorhören**. **Spur ohne Effekte** deaktiviert die Bearbeitung einer einzelnen Spur auch im Export.

Über **Stumm** kannst du die Melodievorlage mithören. **Aktiv** bestimmt unabhängig davon, ob sie zur Tonhöhenkorrektur dient. Die Vorlage selbst bleibt aus dem Export heraus. In den **Einstellungen** kannst du Eingang und Ausgang für Aufnahme und Wiedergabe auswählen.

Klicke oben auf den Clipnamen zum Markieren oder links auf den Spurnamen für alle Clips dieser Spur. Ziehe am jeweiligen Namen, um die Auswahl zu verschieben. Ein Klick in die Wellenform setzt den Abspielkopf.

**Natürlich** korrigiert die Mitte gesungener Töne. Bei kurzen Silben, Glissandi und unsicherer Tonhöhe greift es weniger ein. Ohne Melodievorlage hilft die Begleitung bei der Notenwahl. Sauber gesungene Töne bleiben auch dann erhalten, wenn in der Begleitung eine Nachbarnote dominiert. **Pop** zieht stärker nach. **Hart** bei 100 % bleibt für einen bewusst deutlich hörbaren Effekt verfügbar.

Unter **Effekte** kannst du Stereo-Hall und Chor unabhängig dosieren oder **Breiter Refrain** auswählen. Die vier leicht versetzten Begleitstimmen folgen der Hauptstimme im Unisono. Die Einstellungen gelten für die gesamte Spur. Für einzelne Abschnitte kannst du mit Strg+D eine Auswahl auf eine eigene Spur kopieren und sie im Original mit Strg+Alt+K durch Stille ersetzen.

## Aus dem Quellcode starten

Die folgenden PowerShell-Befehle laufen im Stammverzeichnis des Repositorys unter Windows x64 mit Python 3.12. Für den Referenz-Automix muss `ffmpeg.exe` beim Start aus dem Quellcode über den PATH erreichbar sein.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\Studioquelle\requirements.txt
.\.venv\Scripts\python.exe .\Studioquelle\songstudio.py
```

## Tests und Windows-Build

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s .\Studioquelle\tests
.\Studioquelle\Bauen.ps1 -Python (Resolve-Path .\.venv\Scripts\python.exe).Path -FFmpegOrdner 'C:\Tools\ffmpeg'
```

Für den Build wähle eine statische Windows-x64-Distribution von FFmpeg mit `bin/ffmpeg.exe` und `LICENSE` im angegebenen Ordner. Das Ergebnis liegt unter `Studioquelle/build/dist/Spurwerk.exe`. [FFmpeg für Windows](https://www.gyan.dev/ffmpeg/builds/)

Mit dem zusätzlichen Parameter `-Installer` baut das Skript auch `Spurwerk-Setup.exe` mit Inno Setup 6. Für ein Release die Versionsnummer in `Studioquelle/version.py` setzen und beide Dateien unter dem Tag `vX.Y.Z` veröffentlichen. Die Updateprüfung verwendet das neueste stabile Release mit diesem Setup-Dateinamen.

Bei 100 % Stärke im reinen Tonartmodus verwendet Spurwerk x42-Autotune. [Lizenz](Studioquelle/x42/COPYING) · [Zugehöriger Quellstand](https://github.com/x42/fat1.lv2/tree/96b3da42673b8bb270e49acc6727ee7f9d53a20d)
