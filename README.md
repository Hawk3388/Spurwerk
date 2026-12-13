# Spurwerk

Spurwerk ist ein Mehrspur-Editor für Windows. Du kannst Mikrofon oder Keyboard aufnehmen, Clips schneiden und Gesang auf ein Instrumental abstimmen. Der Automix kann eine separate Originalstimme als Melodie- und Klangvorlage verwenden.

## Download

Lade **Spurwerk.exe** für Windows x64 herunter und starte sie per Doppelklick. Python, FFmpeg und die Audio-Laufzeit sind im Download enthalten. [Aktuelles Release](https://github.com/Hawk3388/Spurwerk/releases/latest)

Über **Projekt öffnen** (Strg+O) lädst du Audacity-Projekte (`.aup4`, `.aup3`, `.aup`) oder eigene `.songstudio`-Projekte. **Instrumental laden** fügt eine Audiodatei als Beat hinzu. Beim Exportieren als WAV oder MP3 verarbeitet Spurwerk die erkannten Gesangstakes. [Schnellstart und Tastenkürzel](Schnellstart.txt)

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

Für die Tonhöhenkorrektur nach Tonart verwendet Spurwerk x42-Autotune. [Lizenz](Studioquelle/x42/COPYING) · [Zugehöriger Quellstand](https://github.com/x42/fat1.lv2/tree/96b3da42673b8bb270e49acc6727ee7f9d53a20d)
