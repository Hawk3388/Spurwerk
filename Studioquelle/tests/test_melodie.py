"""Regressionen für zeitabhängige Ziele, Clippositionen und den stummen Referenzkanal."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mischpult import Asset, Mixer, RATE, Track


def tone(hz):
    phase=2*np.pi*hz*np.arange(RATE)/RATE
    return (.2*np.sin(phase)+.04*np.sin(2*phase)).astype("float32")


def track(role,frequencies):
    samples=np.concatenate([tone(f) for f in frequencies])[:,None]
    return Track(Asset(samples),role,role,len(samples),clarity=False,balance=False,strength=100)


class MelodyTests(unittest.TestCase):
    def setUp(self):
        self.mixer=Mixer()
        self.voice=replace(track("Gesang",(452,452)),solo=True)
        self.beat=track("Beat",(440,493.88))
        self.guide=track("Melodievorlage",(392,523.25))

    def assert_notes(self,tracks,notes):
        audio,_=self.mixer.render(tracks)
        for second,expected in enumerate(notes):
            start=second*RATE+RATE//4
            part=audio[start:start+RATE//2,0]
            spectrum=np.abs(np.fft.rfft(part*np.hanning(len(part)),n=4*RATE))
            self.assertAlmostEqual(np.argmax(spectrum)/4,expected,delta=2.)

    def test_changing_instrumental_and_reference(self):
        self.assert_notes([self.voice,self.beat],(440,493.88))
        self.assert_notes([self.voice,self.beat,self.guide],(392,523.25))
        self.assert_notes([self.voice,self.beat,replace(self.guide,mute=True)],(440,493.88))

    def test_aligned_trimmed_reference_and_bypass(self):
        guide=replace(self.guide,start=RATE,offset=RATE)
        self.assert_notes([self.voice,self.beat,guide],(440,523.25))
        self.assert_notes([replace(self.voice,dry=True),self.beat,guide],(452,452))

    def test_guide_does_not_extend_or_enter_export(self):
        guide=replace(self.guide,offset=4*RATE,solo=True)
        actual,_=self.mixer.render([self.beat,guide])
        np.testing.assert_array_equal(actual[:,0],self.beat.clip[:,0])
        self.assertEqual(len(self.mixer.render([guide])[0]),0)


if __name__=="__main__":
    unittest.main()

