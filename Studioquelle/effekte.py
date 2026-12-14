"""Stereo-Effektwege für Stimme und Begleitstimmen. Der Direktschall bleibt separat."""
from functools import lru_cache
def space(audio):
    out = audio.copy()
    for seconds, gain in ((.031, .095), (.049, .072), (.077, .05), (.113, .035), (.171, .02)):
        shift = round(RATE * seconds)
        if shift < len(out):
            out[shift:] += audio[:-shift, ::-1] * gain
    return out


import numpy as np
from scipy import signal

from melodie import RATE


@lru_cache(maxsize=1)
def hall_impulse():
    """Deterministic diffuse stereo field with early reflections and a dark tail."""
    rng = np.random.default_rng(413)
    time = np.arange(round(1.65 * RATE)) / RATE
    ir = np.zeros((len(time), 2), np.float32)
    for channel in range(2):
        noise = rng.normal(size=len(time))
        early = signal.sosfilt(signal.butter(2, 6500, fs=RATE, output="sos"), noise)
        late = signal.sosfilt(signal.butter(2, 2900, fs=RATE, output="sos"), noise)
        diffuse = (early * np.exp(-8*time) + late * np.exp(-4.6*time)) * np.minimum(1, time/.045)
        ir[:,channel] = diffuse / np.linalg.norm(diffuse)
        for ms, level in ((3,.26), (14,-.18), (23,.15), (41,.11)):
            ir[int((ms + rng.uniform(-2,2)) * RATE / 1000),channel] += level
    return ir


def tail(hall, choir):
    return int(.03 * RATE) + len(hall_impulse()) - 1 if hall else int(.065 * RATE) if choir else 0


def send(samples, hall, choir):
    """Wet stereo return only. Keep the lead intelligible with predelay and band limiting."""
    result = np.zeros((len(samples)+tail(hall, choir), 2), np.float32)
    if not (hall or choir) or not len(samples):
        return result
    source = samples.mean(axis=1) if samples.ndim == 2 else samples
    band = signal.butter(2, (165, 6800), btype="bandpass", fs=RATE, output="sos")
    voice = signal.sosfilt(band, source).astype(np.float32)
    if choir:
        # Four independently drifting unison takes, two on each side.
        voices = ((.018,.29,0.), (.026,.36,3.2), (.043,.21,4.4), (.052,.26,1.3))
        for start in range(0, len(voice)+int(.065*RATE), RATE*4):
            i = np.arange(start, min(start+RATE*4, len(voice)+int(.065*RATE)))
            for k,(delay,hz,phase) in enumerate(voices):
                pos = i - RATE*(delay + .0034*np.sin(i*(2*np.pi*hz/RATE)+phase))
                j = np.floor(pos).astype(np.int64)
                valid = (j>=0) & (j+1<len(voice))
                frac = pos[valid]-j[valid]
                j = j[valid]
                result[i[valid],k%2] += (voice[j]*(1-frac)+voice[j+1]*frac) * (.36*choir/100)
    if hall:
        delay = int(.03 * RATE)
        for ch, impulse in enumerate(hall_impulse().T):
            result[delay:,ch] += signal.oaconvolve(voice, impulse) * (.42*hall/100)
    return result
