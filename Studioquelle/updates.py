"""Manual, per-user updates from the stable Spurwerk release channel."""
from dataclasses import dataclass
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request

from version import VERSION


REPOSITORY = "Hawk3388/Spurwerk"
LATEST = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
INSTALLER = "Spurwerk-Setup.exe"
APP_DATA = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Spurwerk"
UPDATE_DIR = APP_DATA / "Updates"


@dataclass(frozen=True)
class Update:
    version: str
    size: int
    checksum: str

    @property
    def url(self):
        return f"https://github.com/{REPOSITORY}/releases/download/v{self.version}/{INSTALLER}"

    @property
    def path(self):
        return UPDATE_DIR / f"Spurwerk-Setup-{self.version}.exe"


class GitHubRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != "https" or target.netloc not in (
            "github.com", "api.github.com", "release-assets.githubusercontent.com",
            "objects.githubusercontent.com",
        ):
            raise ValueError("Unerwartetes Downloadziel. Das Update wurde gestoppt.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url):
    request = Request(url, headers={"User-Agent": f"Spurwerk/{VERSION}"})
    try:
        return build_opener(GitHubRedirect).open(request, timeout=20)
    except HTTPError as exc:
        if exc.code in (403, 429):
            raise ValueError("GitHub begrenzt die Anfragen. Versuche es später erneut.") from exc
        raise


def check_update(current=VERSION):
    with _open(LATEST) as response:
        data = json.loads(response.read(1024 * 1024))
    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        raise ValueError("Die veröffentlichte Version konnte nicht geprüft werden.")
    tag = data.get("tag_name")
    if not isinstance(tag, str) or not re.fullmatch(r"v\d{1,5}\.\d{1,5}\.\d{1,5}", tag):
        raise ValueError("Die Versionsnummer des Updates ist ungültig.")
    version = tag[1:]
    if tuple(map(int, version.split("."))) <= tuple(map(int, current.split("."))):
        return None
    for asset in data.get("assets", []):
        if asset.get("name") != INSTALLER or asset.get("state") != "uploaded":
            continue
        digest = asset.get("digest") or ""
        size = asset.get("size")
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest) or type(size) is not int or not 0 < size <= 1024**3:
            break
        return Update(version, size, digest.split(":")[1])
    raise ValueError("Für dieses Update fehlt ein prüfbares Windows-Setup. Versuche es später erneut.")


def download(update, progress, cancelled):
    """Only publish a complete file with the digest supplied by the release API."""
    UPDATE_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    received = 0
    with tempfile.TemporaryDirectory(dir=UPDATE_DIR) as folder:
        temp = Path(folder) / "setup.part"
        with _open(update.url) as response, temp.open("xb") as file:
            while not cancelled.is_set():
                block = response.read(256 * 1024)
                if not block:
                    break
                received += len(block)
                if received > update.size:
                    raise ValueError("Die Größe des Downloads stimmt nicht mit dem Release überein.")
                file.write(block)
                digest.update(block)
                progress(received)
        if cancelled.is_set():
            return None
        if received != update.size or digest.hexdigest() != update.checksum:
            raise ValueError("Die Prüfung des Downloads ist fehlgeschlagen. Bitte erneut herunterladen.")
        os.replace(temp, update.path)
        return update.path


def install(update):
    # The save dialog can stay open indefinitely. Verify again before starting setup.
    with update.path.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != update.checksum:
            raise ValueError("Das Setup wurde verändert. Bitte erneut herunterladen.")
    subprocess.Popen([str(update.path), "/SILENT", "/NORESTART", "/SPURWERKUPDATE=1"],
                     cwd=UPDATE_DIR, env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})


def remove_installed_setup():
    try:
        (UPDATE_DIR / f"Spurwerk-Setup-{VERSION}.exe").unlink(missing_ok=True)
    except OSError:
        pass  # The installer may still be exiting on the first launch.


def error_message(exc):
    if isinstance(exc, (OSError, http.client.HTTPException)):
        if isinstance(exc, (PermissionError, FileNotFoundError)):
            return "Spurwerk kann das Setup nicht speichern oder starten. Prüfe die Zugriffsrechte."
        return "Das Update ist gerade nicht erreichbar. Prüfe die Verbindung und versuche es erneut."
    if isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError):
        return str(exc)
    return "Spurwerk konnte die Updateinformationen nicht lesen."
