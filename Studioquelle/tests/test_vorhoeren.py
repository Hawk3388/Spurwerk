from dataclasses import replace
from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import vorhoeren
import einstellungen
from autoexport import export_mix, export_master
from mischpult import Asset, Track, Mixer, RATE, atomic_file
from transport import DeviceAudio, Transport, output_audio


class PlaybackTests(unittest.TestCase):
    def setUp(self):
        self.beat = Track(Asset(np.full((RATE, 2), .1, np.float32)), "Beat", "Beat", RATE)
        self.guide = replace(self.beat, role="Melodievorlage", monitor_guide=True, offset=RATE//2)

    def test_guide_only_and_guide_in_mix_never_leak_into_export(self):
        for tracks in ([self.guide], [self.beat, self.guide]):
            raw, refs, _ = vorhoeren.original(tracks)
            clean, _ = Mixer().render(tracks)
            live = vorhoeren.monitor(clean, refs, len(raw))
            np.testing.assert_array_equal(raw, live)
            self.assertEqual(len(raw), RATE + RATE//2)
            self.assertAlmostEqual(live[-1, 0], .1)
            if len(tracks) == 1:
                self.assertFalse(len(clean))
            else:
                with tempfile.TemporaryDirectory() as folder:
                    dest = Path(folder) / "mix.wav"
                    steps = []
                    export_mix(dest, tracks, Mixer(), clean, progress=lambda v, _: steps.append(v))
                    np.testing.assert_allclose(sf.read(dest)[0], self.beat.clip, atol=2e-7)
                    self.assertEqual(steps, sorted(steps))
                    self.assertEqual(steps[-1], 100)
        self.assertEqual(vorhoeren.original([self.guide, replace(self.beat, solo=True)])[1], [])

    def test_audition_does_not_change_position_or_restart_loop(self):
        t = Transport()
        t.out_channels = 2
        t.set_audio(self.beat.clip, np.zeros_like(self.beat.clip))
        t.position, t.loop_start = RATE-10, 4
        out = np.empty((650,2), np.float32)
        t.blend = 0.
        t.send(out, len(out))
        self.assertEqual(t.position, 644)
        self.assertAlmostEqual(out[-1,0], 0.)
        self.assertTrue(np.all(np.diff(out[:,0]) <= 0))
        for target in (.5, 1.):
            t.blend = target
            t.send(out, len(out))
            self.assertAlmostEqual(out[-1,1], .1*target)
        self.assertEqual(t.position, 1944)

    def test_device_blocks_match_whole_resample_even_after_seek(self):
        audio = np.random.default_rng(42).standard_normal((RATE,2)).astype(np.float32)
        for rate in (48000, 32000, 96000, 44100):
            for channels in (1, 2):
                live = DeviceAudio(audio, rate, channels)
                expected = output_audio(audio, rate, channels)
                self.assertEqual(len(live), len(expected))
                for start in (0, 511, 17700, len(live)-201):
                    np.testing.assert_allclose(live[start:start+1024], expected[start:start+1024], atol=2e-6)

    def test_device_preferences_survive_renumbering_and_missing_hardware(self):
        mic = dict(max_input_channels=1, max_output_channels=0)
        phones = dict(max_input_channels=0, max_output_channels=2)
        with tempfile.TemporaryDirectory() as folder, patch.object(einstellungen, "DEVICE_FILE", Path(folder)/"audio.json"):
            einstellungen.DEVICE_FILE.write_text('["USB Mic", "Kopfhoerer"]')
            with patch.object(einstellungen, "devices", return_value=[(2,"Kopfhoerer",phones),(7,"USB Mic",mic)]):
                self.assertEqual(einstellungen.saved_devices(), (7,2))
                self.assertEqual(len(einstellungen.device_choices()[0]),2)
            with patch.object(einstellungen, "devices", return_value=[]):
                self.assertEqual(einstellungen.saved_devices(), (None,None))

    def test_locked_output_retries_and_keeps_existing_file(self):
        with tempfile.TemporaryDirectory() as folder, patch("mischpult.time.sleep"):
            dest = Path(folder)/"mix.mp3"
            dest.write_bytes(b"before")
            actual = os.replace
            attempts = []
            def locked(src, dst):
                attempts.append(src)
                if len(attempts) < 3:
                    raise PermissionError("locked")
                actual(src, dst)
            with patch("mischpult.os.replace", side_effect=locked):
                atomic_file(dest, lambda temp: Path(temp).write_bytes(b"after"))
            self.assertEqual(len(attempts), 3)
            self.assertEqual(dest.read_bytes(), b"after")
            with patch("mischpult.os.replace", side_effect=PermissionError("locked")):
                with self.assertRaisesRegex(PermissionError, "mix.mp3"):
                    atomic_file(dest, lambda temp: Path(temp).write_bytes(b"broken"))
            self.assertEqual(dest.read_bytes(), b"after")
            self.assertEqual(list(dest.parent.iterdir()), [dest])

    @unittest.skipUnless(os.name == "nt", "Windows sharing violation")
    def test_short_windows_sharing_violation(self):
        from threading import Timer
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder)/"audio.mp3"
            def write(temp):
                Path(temp).write_bytes(b"mp3")
                lock = open(temp, "rb")
                Timer(.16, lock.close).start()
            atomic_file(dest, write)
            self.assertEqual(dest.read_bytes(), b"mp3")

    def test_cached_master_outputs_same_samples(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder)/"master.wav"
            export_master(dest, self.beat.clip, lambda *_:None)
            np.testing.assert_allclose(sf.read(dest)[0], self.beat.clip, atol=2e-7)
