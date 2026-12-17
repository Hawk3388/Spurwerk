"""Editable notes in project samples and a small polyphonic synthesizer."""
from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np

from pegel import RATE


SOUNDS = ("Bass", "E-Piano", "Pluck", "Fläche")
LOW, HIGH = 24, 96
NAMES = ("C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "B", "H")


def name(pitch):
    return NAMES[pitch % 12] + str(pitch // 12 - 1)


@dataclass(frozen=True, order=True)
class Note:
    start: int
    end: int
    pitch: int
    velocity: int = 96

    def __post_init__(self):
        if (not all(type(n) is int for n in (self.start, self.end, self.pitch, self.velocity))
                or not 0 <= self.start < self.end <= RATE*60*60*6
                or not LOW <= self.pitch <= HIGH or not 1 <= self.velocity <= 127):
            raise ValueError("Ungültige Note in der Instrumentenspur.")

    def shift(self, frames):
        return replace(self, start=self.start+frames, end=self.end+frames)


def retime(notes, old, new):
    # Round absolute boundaries so a long sequence never accumulates beat drift.
    for note in notes:
        start = round(note.start*old/new)
        yield replace(note, start=start, end=max(start+1, round(note.end*old/new)))


def clip_notes(clips):
    for clip in clips:
        for n in clip.asset.score:
            a, b = max(n.start, clip.start), min(n.end, clip.stop)
            if a < b:
                delta = clip.offset-clip.start
                yield replace(n, start=a+delta, end=b+delta)


def chords(notes):
    """Render overlapping notes together, with no silent buffers between phrases."""
    group = []
    end = 0
    for note in sorted(notes):
        if group and note.start >= end:
            yield group[0].start, tuple(n.shift(-group[0].start) for n in group)
            group = []
        end = max(end, note.end)
        group.append(note)
    if group:
        yield group[0].start, tuple(n.shift(-group[0].start) for n in group)


def tone(sound, pitch, frames):
    if frames > RATE*120:
        raise ValueError("Ein einzelner Ton darf höchstens zwei Minuten dauern.")
    render = _short_tone if frames <= RATE*2 else _oscillator
    return render(sound, pitch, frames)


def _oscillator(sound, pitch, frames):
    """Oscillator envelopes include the release within the drawn note."""
    t = np.arange(frames, dtype=np.float64) / RATE
    hz = 440 * 2**((pitch-69)/12)
    phase = (2*np.pi*hz)*t
    if sound == "Bass":
        attack, release = .005, .045
        body = np.sin(phase) + .32*np.sin(2*phase) + .16*np.sin(3*phase)
        body += .22*np.exp(-14*t)*np.sin(5*phase)
        body *= .76 + .24*np.exp(-4*t)
    elif sound == "E-Piano":
        attack, release = .004, .085
        body = np.sin(phase + .75*np.exp(-6*t)*np.sin(2*phase))
        body += .24*np.exp(-5*t)*np.sin(phase*3.01)
        body *= .22 + .78*np.exp(-1.85*t)
    elif sound == "Pluck":
        attack, release = .002, .035
        body = np.sin(phase) + .48*np.sin(2*phase) + .23*np.sin(3*phase)
        body *= np.exp(-6*t)
    elif sound == "Fläche":
        attack, release = .11, .16
        body = .5*np.sin(phase) + .29*np.sin(.997*phase) + .29*np.sin(1.003*phase)
        body += .22*np.sin(2*phase) + .1*np.sin(3*phase)
    else:
        raise ValueError("Unbekannter Instrumentenklang.")
    for side, seconds in ((body, attack), (body[::-1], release)):
        size = min(max(1,frames//2), round(seconds*RATE))
        side[:size] *= .5-.5*np.cos(np.linspace(0, np.pi, size))
    result = (.24*body).astype(np.float32)
    result.flags.writeable = False
    return result


_short_tone = lru_cache(maxsize=96)(_oscillator)


def synthesize(sound, score):
    length = max(n.end for n in score)
    if length > RATE*60*30:
        raise ValueError("Bitte die zusammenhängende Notenfolge in kürzere Abschnitte teilen.")
    audio = np.zeros((length, 1), np.float32)
    for note in score:
        samples = tone(sound, note.pitch, note.end-note.start)
        audio[note.start:note.end,0] += samples*(note.velocity/100)
    return audio
