"""Natural pitch correction across registers, articulation and backing tracks."""
from dataclasses import replace
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import melodie
from mischpult import Asset, Mixer, RATE, Track
from autoexport import export_mix
import profi_mix


def tone(midi, level=.12, fundamental=1., role="Gesang"):
    frequency = 440 * 2**((midi-69)/12)
    phase = np.cumsum(np.broadcast_to(frequency, (2*RATE,)) * (2*np.pi/RATE))
    wave = level * (fundamental*np.sin(phase) + np.sin(2*phase) + .12*np.sin(3*phase))
    return Track(Asset(wave[:,None]), role, role, len(phase), clarity=False, balance=False)


class NaturalTuningTests(unittest.TestCase):
    def setUp(self):
        self.t = np.arange(2*RATE)/RATE

    def tearDown(self):
        melodie.clear_cache()

    def test_strong_overtone_across_registers_and_levels(self):
        for hz in (57., 82., 122., 227., 340., 540., 712., 960.):
            for level in (.12, .0008):
                with self.subTest(hz=hz, level=level):
                    voice = tone(69+12*np.log2(hz/440), level, fundamental=.14)
                    pitch, _, voiced = melodie.pitches(voice.asset,0,voice.stop)
                    self.assertGreater(voiced.mean(), .9)
                    self.assertLess(abs(1200*np.log2(np.median(pitch[voiced])/hz)), 7.)

    def test_vibrato_survives_while_centres_move_closer(self):
        for base in (36, 45, 57, 63, 69, 76, 79):
            with self.subTest(base=base):
                voice = tone(base+.28+.32*np.sin(2*np.pi*5.5*self.t))
                output, _ = Mixer().render([voice])
                self.assertEqual(len(output), len(self.t))
                hz, _, valid, _ = profi_mix.yin(output[:,0])
                self.assertGreater(valid.mean(), .9)
                result = 69 + 12*np.log2(hz[20:-20]/440) - base
                self.assertLess(abs(result.mean()), .16)
                self.assertGreater(result.std(), .15)
                self.assertLess(result.std(), .26)

    def test_steady_note_is_not_pulled_to_neighbouring_instrument(self):
        voice = replace(tone(69), solo=True)
        for note in (68,70):
            beat = tone(note, role="Beat")
            actual, _ = Mixer().render([beat, voice])
            np.testing.assert_array_equal(actual[:,0], voice.clip[:,0])
        # With an actual guide, the same interval is a valid melodic cue.
        guide = tone(70, role="Melodievorlage")
        sources = melodie.context([guide],voice,"music")
        _, _, ratio, counts = melodie.correction_plan(voice,0,sources)
        self.assertGreater(counts[1], 180)
        self.assertGreater(np.median(12*np.log2(ratio)), .50)

    def test_between_notes_does_not_flutter_in_either_engine(self):
        voice = tone(57+.49+.04*np.sin(2*np.pi*4*self.t))
        hz, error, voiced, step = profi_mix.yin(voice.clip[:,0])
        _, _, editor, _ = melodie.correction_plan(voice,0,())
        master, _, _ = profi_mix.autotune_ratios(hz,voiced,step,list(range(12)),.65,8,error=error)
        for ratios in (editor, master):
            cents = 1200*np.log2(ratios[20:-20])
            self.assertLess(np.ptp(cents), 10.)

    def test_conflicting_guide_has_a_soft_limit_in_natural_mode(self):
        hz = np.full(150, 220.)
        voiced = np.ones(150, bool)
        for reference in (55., 59., 60.):
            guide = np.full(150, reference)
            _, corr, _ = profi_mix.autotune_ratios(hz,voiced,.01,list(range(12)),.65,8,guide)
            self.assertLessEqual(np.max(abs(corr)), 1.)
            if reference == 60.:
                np.testing.assert_array_equal(corr, 0.)
            else:
                self.assertGreater(np.median(abs(corr)), .8)

    def test_inferred_key_does_not_introduce_a_new_jump(self):
        # E/F both belong to C major. A/A sharp crosses the fallback to chromatic.
        for note in (64.49, 57.67):
            voice = tone(note+.04*np.sin(2*np.pi*4*self.t))
            _, _, ratios, _ = melodie.correction_plan(voice,1,())
            cents = 1200*np.log2(ratios[20:-20])
            self.assertLess(np.ptp(cents), 10.)

    def test_short_syllables_and_unstable_pitches_are_left_alone(self):
        for n, error in ((7,.01),(70,.19)):
            midi = np.full(n, 57.37)
            delta = melodie.expressive_delta(midi,np.full(n,57.),.65,8,.01,
                                              error=np.full(n,error),guided=True)
            np.testing.assert_array_equal(delta, 0)
        rap = tone(57 + 4*np.sin(2*np.pi*2*self.t))
        for mode in ("music","scale"):
            output,_ = Mixer().render([replace(rap,tuning_mode=mode)])
            np.testing.assert_array_equal(output[:,0], rap.clip[:,0])

    def test_unmodified_passage_within_corrected_phrase(self):
        voice = tone(57.28)
        hz,_,voiced = melodie.pitches(voice.asset,0,voice.stop)
        ratio = np.full_like(hz, 2**(-.18/12))
        ratio[65:135] = 1.
        output = melodie.apply_contour(voice.clip,hz,voiced,ratio)
        np.testing.assert_array_equal(output[70*441:130*441],voice.clip[70*441:130*441])
        self.assertGreater(np.max(abs(output-voice.clip)), .05)

    def test_auto_export_without_guide_matches_natural_preview(self):
        voice = replace(tone(57.35), auto_mix=True)
        tracks = [tone(45,role="Beat"),voice]
        expected,_ = Mixer().render(tracks)
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)/"natural.wav"
            self.assertEqual(export_mix(out,tracks,Mixer()),"Gesangs-Automix")
            actual,rate = sf.read(out)
            self.assertEqual(rate,RATE)
            np.testing.assert_allclose(actual, expected, atol=2e-7)
