"""Signal-level regressions for export and the editor's melody correction."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import melodie
import profi_mix as mix


def modulated_voice(seconds):
    t = np.arange(mix.SR * seconds) / mix.SR
    points = np.arange(0, seconds, .057)
    levels = np.random.default_rng(42).uniform(.4, 1, len(points))
    return (np.interp(t, points, levels) * np.sin(2*np.pi*192*t)).astype("float32")


class TuningTests(unittest.TestCase):
    def test_sustained_phrase_cannot_be_cut_to_match_an_offset_reference(self):
        x = modulated_voice(8)
        ref = np.roll(x, round(.17 * mix.SR))
        y, shifts = mix.align_phrases(x, ref)
        self.assertEqual(shifts, [])
        self.assertEqual(mix.track_offset(x, ref)[0], 0)
        np.testing.assert_array_equal(x, y)
        np.testing.assert_allclose(mix.gate(x), x, atol=1e-6)

    def test_real_pause_allows_a_safe_shift(self):
        x = np.pad(modulated_voice(2), mix.SR)
        ref = np.roll(x, round(.10 * mix.SR))
        y, shifts = mix.align_phrases(x, ref)
        self.assertEqual([ms for _, ms, _ in shifts], [100])
        np.testing.assert_allclose(y, ref, atol=1e-6)

    def test_interrupted_pitch_detection_and_register_change(self):
        hz = np.full(100, 145.)
        hz[14:19] *= 2
        hz[55:] *= 2
        error = np.zeros(100)
        error[20:22] = .24
        error[31:33] = .24
        loud = np.ones(100, bool)
        loud[31:33] = False
        voiced = (error < .2) & loud
        melodie.stable_pitch(hz, error, voiced, loud)
        self.assertTrue(voiced[20:22].all())
        self.assertFalse(voiced[31:33].any())
        np.testing.assert_allclose(hz[:55], 145.)
        np.testing.assert_allclose(hz[55:], 290.)

    def test_brief_reference_glitches_and_intentional_note_change(self):
        hz = np.full(200, 220.)
        voiced = np.ones(len(hz), bool)
        ref = np.full(len(hz), 57.)
        ref[5:90:10] = 62
        ref[100:] = 62
        _, correction, _ = mix.autotune_ratios(hz, voiced, .01, list(range(12)), 1, 8, ref)
        self.assertLess(np.abs(correction[:90]).max(), .01)
        self.assertAlmostEqual(correction[-1], 5, places=4)
        self.assertLessEqual(np.abs(np.diff(correction)).max(), .651)

    def test_reference_notes_must_overlap_the_voice(self):
        voiced = np.zeros(100, bool)
        voiced[20:85] = True
        notes = [(4, 17, 58), (35, 38, 63), (40, 60, 59), (60, 80, 61)]
        target = mix.melodie_silben(np.full(100, 220.), voiced, notes, [(0, 1)])
        self.assertTrue(np.isnan(target[:40]).all())
        np.testing.assert_array_equal(target[40:60], 59)
        np.testing.assert_array_equal(target[60:80], 61)
        self.assertTrue(np.isnan(target[80:]).all())

    def test_fractional_pitch_periods_and_stereo(self):
        t = np.arange(2*mix.SR) / mix.SR
        for hz in (88., 246., 493., 786.):
            with self.subTest(hz=hz):
                x = np.sin(2*np.pi*hz*t).astype("float32")
                pitch = np.full(200, hz)
                voiced = np.ones(200, bool)
                ratio = np.full(200, 2**(-2/12))
                y = mix.psola(x, pitch, voiced, ratio, .01)
                stereo = melodie.apply_contour(np.column_stack((x, -x)), pitch, voiced, ratio)
                np.testing.assert_array_equal(stereo[:, 0], y)
                np.testing.assert_array_equal(stereo[:, 1], -y)
                peak = np.argmax(abs(np.fft.rfft(y*np.hanning(len(y))))) / 2
                self.assertAlmostEqual(peak, hz*ratio[0], delta=.3)
                self.assertGreater(mix.frame_rms(y[2000:-2000], 1323).min(), .5)

    def test_fast_syllables_keep_consonants_and_silences(self):
        rng = np.random.default_rng(108)
        parts = []
        for hz in (98, 131, 175, 260, 340, 293, 220, 147):
            phase = np.arange(11*441) * (2*np.pi*hz/mix.SR)
            vowel = .2*np.sin(phase) + .11*np.sin(phase*2)
            parts.extend((vowel, rng.normal(0, .04, 5*441), np.zeros(5*441)))
        x = np.concatenate(parts).astype("float32")
        hz, _, voiced, step = mix.yin(x)
        self.assertGreater(voiced.sum(), 40)
        ratio, _, _ = mix.autotune_ratios(hz, voiced, step, [0,2,4,5,7,9,11], 1, 8)
        y = mix.psola(x, hz, voiced, ratio, step)
        self.assertEqual(len(y), len(x))
        self.assertTrue(np.isfinite(y).all())
        for start in range(0, len(x), 21*441):
            consonant = slice(start+12*441, start+20*441)
            np.testing.assert_array_equal(y[consonant], x[consonant])
            self.assertGreater(mix.frame_rms(y[start:start+10*441], 441).min(), .06)
