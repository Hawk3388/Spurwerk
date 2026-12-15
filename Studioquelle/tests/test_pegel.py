"""Level matching at import, recording, early playback and final mix."""
from dataclasses import replace
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pegel
import schnitt
import vorhoeren
from autoexport import export_mix
from mischpult import Asset, Clip, Mixer, RATE, Track, from_file, load_project, save_project


def track(role, samples, **kwargs):
    return Track(Asset(samples), role, role, len(samples), tune=False, clarity=False, **kwargs)


class LevelsTests(unittest.TestCase):
    def setUp(self):
        self.beat = track("Beat", np.full((RATE,2), (.1,-.1), np.float32))
        self.quiet = track("Gesang", np.full((RATE,1), .01, np.float32))

    def test_quiet_and_loud_voice_match_in_preview_and_mix(self):
        for value in (.01, .5):
            voice = track("Gesang", np.full((RATE,1),value,np.float32))
            for channels in (1,2):
                samples = np.repeat(voice.clip, channels, axis=1)
                tracks = [track("Gesang",samples),self.beat]
                raw, _, _, music = vorhoeren.prepare(tracks)
                wet,_ = Mixer().render(tracks,music=music)
                np.testing.assert_allclose(raw-self.beat.clip,.09,atol=1e-6)
                np.testing.assert_allclose(wet,raw,atol=1e-6)
                np.testing.assert_array_equal(tracks[0].clip,samples)

    def test_import_music_later_and_save_manual_adjustment(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"stimme.wav"
            t = np.arange(RATE)/RATE
            samples = (.0141421356*np.sin(2*np.pi*220*t)).astype(np.float32)
            sf.write(path,samples,RATE,subtype="FLOAT")
            voice = from_file(path,"Gesang")
            np.testing.assert_array_equal(vorhoeren.original([voice])[0][:,0],samples)
            tracks = [self.beat, replace(voice,gain=-6.0206)]
            dest = path.with_suffix(".songstudio")
            save_project(dest,tracks)
            loaded = load_project(dest)
            raw = vorhoeren.original(loaded)[0]
            np.testing.assert_allclose(pegel.levels(raw-self.beat.clip),.045,atol=1e-6)
            np.testing.assert_array_equal(loaded[1].clip[:,0],samples)
            output = Path(folder)/"mix.wav"
            export_mix(output,loaded,Mixer())
            audio,_ = sf.read(output)
            self.assertAlmostEqual(np.median(pegel.levels(audio-self.beat.clip)), .045, delta=.002)

    def test_only_overlapping_music_counts_and_splits_do_not_pump(self):
        music = np.full((4*RATE,2), .36,np.float32)
        music[2*RATE:3*RATE] = .08
        samples = np.zeros((3*RATE,1),np.float32)
        samples[RATE:2*RATE] = .04
        beat = track("Keyboard",music)
        voice = track("Gesang",samples,offset=RATE)
        for take in (voice,schnitt.split(voice,(RATE+1000,2*RATE+4000))):
            raw = vorhoeren.original([beat,take])[0]
            mix = Mixer().render([beat,take])[0]
            np.testing.assert_allclose(raw,mix,atol=1e-6)
            np.testing.assert_allclose(mix[2*RATE:3*RATE]-music[2*RATE:3*RATE],.072,atol=1e-6)
            np.testing.assert_array_equal(mix[:2*RATE],music[:2*RATE])

    def test_separate_recordings_each_get_their_own_gain(self):
        soft = self.quiet.asset
        loud = Asset(np.full((RATE,1),.45,np.float32))
        lane = Track.empty("Mono 1",1).with_clips([
            Clip(soft,0,RATE//2,0),Clip(loud,0,RATE//2,RATE//2)])
        self.assertTrue(lane.balance)
        mix = Mixer().render([self.beat,lane])[0]
        np.testing.assert_allclose(mix-self.beat.clip,.09,atol=1e-6)

    def test_no_music_muted_guide_bypass_and_solo(self):
        for backing in (replace(self.beat,mute=True),replace(self.beat,role="Melodievorlage"),
                        replace(self.beat,offset=RATE)):
            tracks = [self.quiet,backing]
            np.testing.assert_allclose(vorhoeren.original(tracks)[0][:RATE,0],.01)
            np.testing.assert_allclose(Mixer().render(tracks)[0][:RATE,0],.01)
        for voice in (replace(self.quiet,balance=False),replace(self.quiet,dry=True)):
            tracks = [self.beat,voice]
            np.testing.assert_allclose(vorhoeren.original(tracks)[0]-self.beat.clip,.01,atol=1e-6)
        solo = [self.beat,replace(self.quiet,solo=True)]
        np.testing.assert_allclose(vorhoeren.original(solo)[0],.09,atol=1e-6)
        np.testing.assert_allclose(Mixer().render(solo)[0],.09,atol=1e-6)

    def test_live_measurement_handles_latency_and_48khz_blocks(self):
        device = SimpleNamespace(blocks=[],rate=48000,trim_latency=800,record_start=RATE)
        music = np.repeat([.4,.1],20)
        meter = pegel.RecordingLevel()
        samples = np.full((48800,1),.01,np.float32)
        samples[:800] = .5
        readings = []
        for start in range(0,len(samples),512):
            device.blocks.append(samples[start:start+512])
            value = meter.update(device,music)
            if value is not None:
                readings.append(value)
        self.assertEqual(len(readings),20)
        np.testing.assert_allclose(readings,9.,rtol=1e-5)
        self.assertIsNone(meter.update(device,music))
