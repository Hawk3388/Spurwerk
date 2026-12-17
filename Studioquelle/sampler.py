"""Multisample playback. See medien/E-Pianos.txt and medien/Saiten.txt."""
from fractions import Fraction
from functools import lru_cache
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from scipy import signal
import soundfile as sf

from pegel import RATE

MEDIA = Path(__file__).with_name("medien")
MODELS = {"E-Piano": "CP80", "Wurli": "EP200", "Gitarre": "Nylon",
          "E-Bass": "Finger", "Pick-Bass": "Pick", "Pluck": "Nylon"}


@lru_cache(maxsize=1)
def regions():
    models = {}
    for path in ("E-Pianos.zip","Saiten.zip"):
        with ZipFile(MEDIA/path) as bank:
            for model, rows in json.loads(bank.read("regions.json")).items():
                models[model] = (path, rows)
    return models


@lru_cache(maxsize=24)
def recording(path, filename):
    with ZipFile(MEDIA/path) as bank:
        data, rate = sf.read(BytesIO(bank.read(filename)), dtype="float32")
    if rate != RATE or data.ndim != 1:
        raise ValueError("Unbekanntes Format in der Klangbank.")
    return data


def sustain(data, frames, hz):
    """Continue a held key from the recorded decay, matching phase across joins."""
    if frames <= len(data):
        return data[:frames]
    fade = min(RATE//12, len(data)//6)
    target = data[-fade:]
    # Find a similar passage about a quarter second earlier, within one period.
    centre = len(data)-fade-min(len(data)//2, RATE//4)
    radius = min(centre, round(RATE/hz))
    search = data[centre-radius:centre+radius+fade]
    start = centre-radius + int(np.argmax(signal.correlate(search,target,mode="valid")))
    loop = data[start:-fade].copy()
    blend = np.linspace(0, 1, fade, dtype=np.float32)
    loop[:fade] = target*(1-blend)+loop[:fade]*blend
    out = np.empty(frames, np.float32)
    edge = len(data)-fade
    out[:edge] = data[:edge]
    out[edge:] = np.resize(loop, frames-edge)
    out[edge:] *= np.exp(-np.arange(frames-edge,dtype=np.float32)*(1.2/RATE))
    return out


def sample(model, pitch, velocity, frames):
    # The table follows the original SFZ velocity bands and key ranges.
    path, rows = regions()[model]
    row = next(r for r in rows if velocity <= r[0] and pitch <= r[1])
    _, _, root, cents, db, filename = row
    raw = recording(path, filename)
    ratio = 2**((root-pitch-cents/100)/12)
    if ratio != 1:
        # Filter before decimation. Include the FIR margin beyond the release.
        frac = Fraction(ratio).limit_denominator(512)
        stop = int(frames/ratio)+48
        raw = signal.resample_poly(raw[:stop],frac.numerator,frac.denominator)
    data = sustain(raw,frames,440*2**((pitch-69)/12))
    return data * (.65 * 10**(db/20))
