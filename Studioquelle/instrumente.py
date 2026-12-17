"""Editable notes in project samples and a small polyphonic synthesizer."""
from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np
from scipy import signal

import sampler
from pegel import RATE


SOUNDS = ("Bass", "Pick-Bass", "E-Piano", "Wurli", "Gitarre", "Pluck", "Fläche")
DEFAULT_TIMBRE = (55, 40, 22)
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


def tone(sound, pitch, frames, velocity=96, brightness=55, release=0):
    """Render a single dry voice. The requested buffer includes its release."""
    if frames-release > RATE*120:
        raise ValueError("Ein einzelner Ton darf höchstens zwei Minuten dauern.")
    render = _short_tone if frames <= RATE*5 else _oscillator
    return render(sound, pitch, frames, velocity, brightness, release)


def _harmonics(phase, count):
    """Multiple-angle recurrence using one sine/cosine pair per oscillator."""
    earlier = 0.
    current = np.sin(phase).astype(np.float32)
    twice_cos = (2*np.cos(phase)).astype(np.float32)
    for _ in range(count):
        earlier,current = current,twice_cos*current-earlier
        yield current


def _strings(sound, pitch, frames, force):
    hz = 440 * 2**((pitch-69)/12)
    t = np.arange(frames,dtype=np.float64) / RATE
    phase = (2*np.pi*hz)*t
    if sound == "Pluck":
        # A pair of slightly detuned strings. Higher partials die away first.
        body = np.zeros(frames)
        for k in range(1, min(17,int(19000/hz)+1)):
            a = np.sin(.23*np.pi*k)/k**(1.35-.35*force)
            partial = phase*k*(1+.000052*k*k)
            pair = np.sin(partial) + .47*np.sin(partial*1.0019)
            body += a*pair*np.exp(-(3.2+.22*k*k)*t)
        nylon = sampler.sample("Nylon",pitch,96,frames)
        return .095*body + nylon*.76*np.exp(-2.8*t), .001
    if sound == "Fläche":
        # Slowly opening filter and two independently moving oscillators.
        opened = .55+.38*(1-np.exp(-2*t))+.07*np.sin(2.4*t)
        a = phase*.998+.14*np.sin(3.13*t)
        b = phase*1.002+.16*np.sin(3.97*t)
        body = .56*np.sin(phase)+.25*np.sin(a)+.25*np.sin(b)
        count = min(17,int(19000/hz)-1)
        slope = (opened**.4).astype(np.float32)
        envelope = slope
        for k,(left,right) in enumerate(zip(_harmonics(a,count),_harmonics(b,count)),2):
            envelope = envelope*slope
            body += (.6*left+.4*right) * (.88*force/k) * envelope
        return .20*body, .08
    raise ValueError("Unbekannter Instrumentenklang.")


def _oscillator(sound, pitch, frames, velocity, brightness, release):
    force = velocity/100
    if sound in ("Pluck","Fläche"):
        body, attack = _strings(sound, pitch, frames, force)
    elif sound in sampler.MODELS:
        model = sampler.MODELS[sound]
        # Blend into recorded upper strings outside the bass sample range.
        bass = model in ("Pick","Finger")
        if bass and pitch>=52:
            model = "Nylon"
        body = sampler.sample(model,pitch,velocity,frames)
        if bass and 44<pitch<52:
            x = (pitch-44)/8
            body = body*np.sqrt(1-x)+sampler.sample("Nylon",pitch,velocity,frames)*np.sqrt(x)
        if bass:
            body = .58*np.tanh(2.15*body)
        attack = .0008
    else:
        raise ValueError("Unbekannter Instrumentenklang.")
    # First-order high shelf. Keep the low notes present at all settings.
    db = (brightness-50)*.18 + (force-.96)*5
    gain = 10**(db/20)
    pole = np.exp(-2*np.pi*(380 if sound in ("Bass","Pick-Bass") else 1350)/RATE)
    low = signal.lfilter([1-pole],[1,-pole],body)
    body = (low + (body-low)*gain) * (force**.86 * gain**(-.18))
    onset = min(frames,round(attack*RATE))
    body[:onset] *= .5-.5*np.cos(np.linspace(0,np.pi,onset))
    tail = release or min(max(1,frames//2),round(.018*RATE))
    decay = np.linspace(0,1,tail)
    body[-tail:] *= (1-decay)**2 * np.exp(-2.2*decay)
    result = body.astype(np.float32)
    result.flags.writeable = False
    return result


_short_tone = lru_cache(maxsize=64)(_oscillator)


@lru_cache(maxsize=1)
def room_impulse():
    """Short, decorrelated reflections. No dry signal or bass in the return."""
    rng = np.random.default_rng(647)
    band = signal.butter(2,(210,7200),fs=RATE,btype="bandpass",output="sos")
    t = np.arange(round(.34*RATE))/RATE
    ir = np.zeros((len(t),2),np.float32)
    for channel in range(2):
        reflections = rng.standard_normal(len(t))*np.exp(-17*t)*np.minimum(1,t/.024)
        for ms in (3,9,16,24):
            reflections[round((ms+channel*2)*RATE/1000)] += 8
        reflections = signal.sosfilt(band,reflections)
        ir[:,channel] = reflections / np.linalg.norm(reflections)
    return ir


def synthesize(sound, score, timbre=DEFAULT_TIMBRE):
    brightness, sustain, room = timbre
    length = max(n.end for n in score)
    if length > RATE*60*30:
        raise ValueError("Bitte die zusammenhängende Notenfolge in kürzere Abschnitte teilen.")
    scale = {"Bass":.32, "Pick-Bass":.30, "Pluck":.85, "Fläche":2.1}.get(sound,1)
    release = round(RATE*scale*(.045+1.35*(sustain/100)**2))
    mono = np.zeros(length+release, np.float32)
    for n in score:
        samples = tone(sound,n.pitch,n.end-n.start+release,n.velocity,brightness,release)
        mono[n.start:n.end+release] += samples
    if not room:
        return mono[:,None]
    impulse = room_impulse()
    delay = round(.011*RATE)
    stereo = np.zeros((len(mono)+delay+len(impulse)-1,2),np.float32)
    stereo[:len(mono)] = mono[:,None]
    for ch in range(2):
        stereo[delay:,ch] += signal.oaconvolve(mono,impulse[:,ch]) * (.45*room/100)
    return stereo
