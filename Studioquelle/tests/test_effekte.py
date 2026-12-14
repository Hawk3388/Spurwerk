"""Check the audible result, bypass, project storage and sample-accurate looping."""
from dataclasses import replace
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import effekte
import melodie
from autoexport import export_mix
from mischpult import Asset, Mixer, RATE, Track, load_project, save_project
from transport import Transport


class EffectsTests(unittest.TestCase):
    def setUp(self):
        time = np.arange(RATE) / RATE
        audio = (.18*np.sin(2*np.pi*222*time)).astype(np.float32)[:,None]
        self.take = Track(Asset(audio),"Lead","Gesang",RATE,clarity=False,balance=False,tune=False)

    def test_return_is_stereo_deterministic_and_leaves_attack_dry(self):
        for hall,choir in ((60,0),(0,60),(50,40)):
            with self.subTest(hall=hall,choir=choir):
                wet = effekte.send(self.take.clip, hall, choir)
                np.testing.assert_array_equal(wet,effekte.send(self.take.clip,hall,choir))
                self.assertEqual(len(wet),RATE+effekte.tail(hall,choir))
                self.assertTrue(np.isfinite(wet).all())
                self.assertLess(abs(wet[:RATE//100]).max(),1e-6)
                self.assertGreater(abs(wet[RATE:]).max(),.001)
                self.assertGreater(np.std(wet[:,0]-wet[:,1]),.001)
                self.assertLess(np.std(wet),np.std(self.take.clip))

    def test_bypass_mute_instrumental_and_cache(self):
        mixer=Mixer()
        wet=replace(self.take,hall=50,choir=40)
        initial=mixer.render([wet])[0]
        for lane in (replace(wet,dry=True),replace(wet,role="Beat"),replace(wet,role="Keyboard")):
            np.testing.assert_array_equal(mixer.render([lane])[0][:,0],self.take.clip[:,0])
        self.assertFalse(mixer.render([replace(wet,mute=True)])[0].any())
        self.assertEqual(len(mixer.render([replace(wet,role="Melodievorlage")])[0]),0)
        np.testing.assert_array_equal(mixer.render([wet])[0],initial)
        mixer.render([replace(wet,dry=True)])
        with patch("effekte.send",side_effect=AssertionError("cache lost")):
            np.testing.assert_array_equal(mixer.render([wet])[0],initial)

    def test_project_and_preview_match_export_without_guide(self):
        for auto in (False,True):
            with tempfile.TemporaryDirectory() as folder:
                path=Path(folder)/"Chor.songstudio"
                save_project(path,[replace(self.take,hall=35,choir=70,auto_mix=auto)])
                lane,=load_project(path)
                self.assertEqual((lane.hall,lane.choir),(35,70))
                mixer=Mixer()
                preview=mixer.render([lane])[0]
                out=path.with_suffix(".wav")
                export_mix(out,[lane],mixer)
                np.testing.assert_allclose(sf.read(out)[0],preview,atol=2e-7)

    def test_natural_tuning_preserves_vibrato_and_rejects_distant_note(self):
        phase=np.arange(200)*.01*2*np.pi*5
        midi=57.28+.11*np.sin(phase)
        delta=melodie.expressive_delta(midi,np.full_like(midi,57.),.65,24,.01)
        tuned=midi+delta
        self.assertTrue(57.05 < tuned.mean() < 57.15)
        self.assertGreater(tuned.std(),.5*midi.std())
        distant=replace(self.take,role="Beat",asset=Asset(
            (.2*np.sin(2*np.pi*261.63*np.arange(RATE)/RATE)).astype(np.float32)[:,None]))
        voice=replace(self.take,solo=True,tune=True,strength=65)
        audio,_=Mixer().render([voice,distant])
        peak=np.argmax(abs(np.fft.rfft(audio[:,0]*np.hanning(RATE))))
        self.assertAlmostEqual(peak,221,delta=1.)

    def test_short_loop_wraps_inside_a_device_block_without_silence(self):
        transport=Transport()
        transport.audio=np.arange(8,dtype=np.float32)[:,None]
        transport.position=6
        transport.loop_start=5
        out=np.zeros((12,1),np.float32)
        transport.send(out,12)
        np.testing.assert_array_equal(out[:,0],[6,7,5,6,7,5,6,7,5,6,7,5])
        self.assertEqual(transport.position,6)
        transport.loop_start=None
        transport.send(out,12)
        np.testing.assert_array_equal(out[:,0],[6,7]+[0]*10)
