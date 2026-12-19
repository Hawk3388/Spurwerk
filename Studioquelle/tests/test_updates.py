import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import updates


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.payload = b"test installer" * 25000
        self.checksum = hashlib.sha256(self.payload).hexdigest()
        self.update = updates.Update("0.10.0", len(self.payload), self.checksum)
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(updates, "UPDATE_DIR", Path(self.directory)))
        self.network = self.enterContext(patch.object(updates, "_open"))

    def test_numeric_version_order_and_fixed_installer_url(self):
        asset = dict(name=updates.INSTALLER, size=len(self.payload), digest="sha256:" + self.checksum,
                     state="uploaded", browser_download_url="https://example.invalid/other.exe")
        release = dict(tag_name="v0.10.0", assets=[dict(name="Songstudio.exe"), asset])
        for current, expected in (("0.9.9", self.update), ("0.10.0", None), ("1.0.0", None)):
            self.network.return_value = io.BytesIO(json.dumps(release).encode())
            self.assertEqual(updates.check_update(current), expected)
        self.assertEqual(self.update.url,
                         "https://github.com/Hawk3388/songstudio/releases/download/v0.10.0/Songstudio-Setup.exe")
        asset.pop("digest")
        self.network.return_value = io.BytesIO(json.dumps(release).encode())
        with self.assertRaises(ValueError):
            updates.check_update("0.9.0")

    def test_incomplete_corrupt_and_cancelled_downloads(self):
        for bad in (self.payload[:-1], self.payload + b"x", b"x" * len(self.payload)):
            self.network.return_value = io.BytesIO(bad)
            with self.assertRaises(ValueError):
                updates.download(self.update, lambda n: None, Event())
        cancel = Event()
        self.network.return_value = io.BytesIO(self.payload)
        self.assertIsNone(updates.download(self.update, lambda n: cancel.set(), cancel))
        self.assertEqual(list(updates.UPDATE_DIR.iterdir()), [])

    @patch("updates.subprocess.Popen")
    def test_install_checks_download_again_after_save_prompt(self, run):
        self.network.return_value = io.BytesIO(self.payload)
        progress = []
        path = updates.download(self.update, progress.append, Event())
        self.assertEqual(progress[-1], len(self.payload))
        self.assertEqual(path.read_bytes(), self.payload)
        updates.install(self.update)
        self.assertEqual(run.call_args.args[0][0], str(path))
        self.assertIn("/SONGSTUDIOUPDATE=1", run.call_args.args[0])
        path.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            updates.install(self.update)
        run.assert_called_once()

    def test_settings_move_over_from_spurwerk(self):
        root = Path(self.directory)
        old, new = root / "Spurwerk", root / "Songstudio"
        (old / "Updates").mkdir(parents=True)
        (old / "audio.json").write_text('{"input": "Mikro"}', encoding="utf-8")
        (old / "exportformat.txt").write_text(".mp3", encoding="utf-8")
        (old / "Updates" / "Spurwerk-Setup-0.5.5.exe").write_bytes(b"setup")
        new.mkdir()
        (new / "exportformat.txt").write_text(".wav", encoding="utf-8")
        with patch.object(updates, "APP_DATA", new), patch.object(updates, "OLD_APP_DATA", old):
            updates.adopt_old_settings()
            updates.adopt_old_settings()
        self.assertEqual((new / "audio.json").read_text(encoding="utf-8"), '{"input": "Mikro"}')
        self.assertEqual((new / "exportformat.txt").read_text(encoding="utf-8"), ".wav")
        self.assertFalse(old.exists())
