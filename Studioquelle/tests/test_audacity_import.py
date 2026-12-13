"""Datenbankblöcke, Audacity-Kanalpaare und das alte AUP-Datenverzeichnis."""
from pathlib import Path
import sqlite3
import struct
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

import numpy as np
import soundfile as sf

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from audacity_import import load_audacity, stretch_audio
from mischpult import RATE, load_project, save_project


def small_project(path):
    root = ET.Element("project", time_signature_tempo="160")
    for channel, block in ((0,1),(1,2)):
        lane = ET.SubElement(root,"wavetrack",name="Stimme",rate=str(RATE),linked=str(3 if channel==0 else 0),
                             channel=str(channel),mute="0",solo="1",gain="0.5")
        clip = ET.SubElement(lane,"waveclip",offset="1",name="Refrain",trimLeft=str(1/RATE))
        if path.suffix.lower() == ".aup4":
            clip.attrib.update(rawAudioTempo="120", clipTempo="120", clipStretchToMatchTempo="0")
        sequence = ET.SubElement(clip,"sequence",numsamples="5")
        ET.SubElement(sequence,"waveblock",start="0",blockid=str(block))
        ET.SubElement(sequence,"waveblock",start="3",blockid="-2")
    names = sorted({name for node in root.iter() for name in (node.tag,*node.attrib)})
    def key(name):
        return struct.pack("<H",names.index(name))
    dictionary = bytearray([0,2])
    for name in names:
        raw = name.encode("utf-16le")
        dictionary.extend(b"\x0f"+key(name)+struct.pack("<H",len(raw))+raw)
    def encode(node):
        parts = [b"\x01"+key(node.tag)]
        for name,value in node.attrib.items():
            raw = value.encode("utf-16le")
            parts.append(b"\x03"+key(name)+struct.pack("<i",len(raw))+raw)
        parts.extend(encode(child) for child in node)
        return b"".join(parts)+b"\x02"+key(node.tag)
    db = sqlite3.connect(path)
    try:
        db.execute("CREATE TABLE project (id INTEGER PRIMARY KEY, dict BLOB, doc BLOB)")
        db.execute("INSERT INTO project VALUES(1,?,?)",(dictionary,encode(root)))
        db.execute("CREATE TABLE sampleblocks (blockid INTEGER PRIMARY KEY, sampleformat INTEGER, samples BLOB)")
        db.executemany("INSERT INTO sampleblocks VALUES(?,?,?)",
                       [(1,0x20001,struct.pack("<hhh",0,8192,-8192)),(2,0x40001,struct.pack("<iii",0,-4194304,4194304))])
        db.commit()
    finally:
        db.close()


class ImportTests(unittest.TestCase):
    def test_channels_trim_silence_and_native_roundtrip(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"Musik.aup3"
            small_project(path)
            original = path.read_bytes()
            tracks,notes = load_audacity(path)
            self.assertFalse(notes)
            self.assertEqual(len(tracks),1)
            native = path.with_suffix(".songstudio")
            save_project(native,tracks)
            track, = load_project(native)
            self.assertEqual((track.name,track.role,track.solo,track.tune),("Stimme","Gesang",True,False))
            self.assertAlmostEqual(track.gain,-6.0206,places=4)
            clip, = track.clips
            self.assertEqual((clip.name,clip.offset,clip.start,clip.stop),("Refrain",RATE+1,1,5))
            np.testing.assert_array_equal(track.clip,[[.25,-.5],[-.25,.5],[0,0],[0,0]])
            self.assertEqual(path.read_bytes(),original)
            self.assertEqual(set(Path(folder).iterdir()),{path,native})

    def test_aup4_stereo_clip_has_independent_tempo(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"Köln & München.AUP4"
            small_project(path)
            original = path.read_bytes()
            tracks, notes = load_audacity(path)
            self.assertFalse(notes)
            track, = tracks
            self.assertEqual((track.channels, track.offset, track.length), (2, RATE+1, 4))
            np.testing.assert_array_equal(track.clip, [[.25,-.5],[-.25,.5],[0,0],[0,0]])
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_legacy_and_missing_audio(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"Lied.aup"
            data = path.parent/"Lied_data"/"e00"/"d00"
            data.mkdir(parents=True)
            path.write_text('<project xmlns="http://audacity.sourceforge.net/xml/" projname="Lied_data">'
                            '<wavetrack name="Keys" rate="44100"><waveclip offset="2"><sequence numsamples="2">'
                            '<waveblock start="0"><simpleblockfile filename="e0000001.au"/></waveblock>'
                            '</sequence></waveclip></wavetrack></project>',encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"_data"):
                load_audacity(path)
            sf.write(data/"e0000001.au",np.array([.25,-.125]),RATE,format="AU",subtype="FLOAT")
            tracks,_ = load_audacity(path)
            self.assertEqual(tracks[0].offset,2*RATE)
            np.testing.assert_array_equal(tracks[0].clip[:,0],[.25,-.125])

    def test_stretched_audio_keeps_pitch_and_stereo_timing(self):
        left = np.sin(np.arange(RATE)*2*np.pi*440/RATE).astype("float32")
        audio = stretch_audio(np.column_stack((left,-left)), round(RATE*4/3))
        self.assertEqual(len(audio),round(RATE*4/3))
        np.testing.assert_array_equal(audio[:,0],-audio[:,1])
        central = audio[4000:-4000,0]
        peak = np.argmax(abs(np.fft.rfft(central*np.hanning(len(central)))))
        self.assertAlmostEqual(peak*RATE/len(central),440,delta=2)
