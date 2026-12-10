"""Minimaler LV2-Host für den eigenständigen x42-Stimmprozessor."""
import ctypes as c
from functools import lru_cache
from pathlib import Path

import numpy as np


class Feature(c.Structure):
    _fields_ = [("uri", c.c_char_p), ("data", c.c_void_p)]


class Descriptor(c.Structure):
    pass


Features = c.POINTER(c.POINTER(Feature))
Handle = c.c_void_p
Descriptor._fields_ = [
    ("uri", c.c_char_p),
    ("create", c.CFUNCTYPE(Handle, c.POINTER(Descriptor), c.c_double, c.c_char_p, Features)),
    ("connect", c.CFUNCTYPE(None, Handle, c.c_uint32, c.c_void_p)),
    ("activate", c.CFUNCTYPE(None, Handle)),
    ("run", c.CFUNCTYPE(None, Handle, c.c_uint32)),
    ("deactivate", c.CFUNCTYPE(None, Handle)),
    ("cleanup", c.CFUNCTYPE(None, Handle)),
    ("extension_data", c.c_void_p),
]
MapURI = c.CFUNCTYPE(c.c_uint32, Handle, c.c_char_p)


class URIMap(c.Structure):
    _fields_ = [("handle", Handle), ("map", MapURI)]


DIRECTORY = Path(__file__).parent / "x42"


@lru_cache(maxsize=1)
def engine():
    library = c.CDLL(str(DIRECTORY / "fat1.dll"))
    library.lv2_descriptor.restype = c.POINTER(Descriptor)
    for index in range(32):
        desc = library.lv2_descriptor(index)
        if not desc:
            break
        if desc.contents.uri == b"http://gareus.org/oss/lv2/fat1#scales":
            return library, desc
    raise RuntimeError("Das Modul für die Tonhöhenkorrektur fehlt.")


def correct(samples, rate, key, strength):
    """Process each channel with identical settings and compensate the reported latency."""
    _, descriptor = engine()
    dsp = descriptor.contents
    ids = {}
    mapper = URIMap(None, MapURI(lambda _, uri: ids.setdefault(uri, len(ids) + 1)))
    feature = Feature(b"http://lv2plug.in/ns/ext/urid#map", c.cast(c.pointer(mapper), Handle))
    features = (c.POINTER(Feature) * 2)(c.pointer(feature), None)
    audio = np.empty_like(samples)
    for channel in range(samples.shape[1]):
        instance = dsp.create(descriptor, rate, (str(DIRECTORY) + "/").encode(), features)
        if not instance:
            raise RuntimeError("Stimmprozessor konnte nicht starten.")
        try:
            # Empty LV2_Atom_Sequence. x42 expects a valid MIDI port even for audio-only use.
            sequence = (c.c_uint32 * 4)(8, mapper.map(None, b"http://lv2plug.in/ns/ext/atom#Sequence"), 0, 0)
            dsp.connect(instance, 0, c.byref(sequence))
            values = (c.c_float * 18)()
            values[5], values[6] = 440, 0.5
            values[7] = 0.20 * (0.10 ** (strength / 100))
            values[8], values[10], values[12] = strength / 100, 2, key
            for port in range(3, 18):
                dsp.connect(instance, port, c.byref(values, port * c.sizeof(c.c_float)))
            if dsp.activate:
                dsp.activate(instance)
            dsp.run(instance, 0)
            latency = int(values[17])
            source = np.pad(np.ascontiguousarray(samples[:, channel]), (0, latency))
            result = np.empty_like(source)
            for start in range(0, len(source), 4096):
                dsp.connect(instance, 1, source.ctypes.data + start * source.itemsize)
                dsp.connect(instance, 2, result.ctypes.data + start * result.itemsize)
                dsp.run(instance, min(4096, len(source) - start))
            audio[:, channel] = result[latency:]
            if dsp.deactivate:
                dsp.deactivate(instance)
        finally:
            dsp.cleanup(instance)
    return audio

