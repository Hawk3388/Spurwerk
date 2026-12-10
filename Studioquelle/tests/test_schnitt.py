"""Samplegenauer Mehrspurschnitt und Projektkompatibilität."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import schnitt
from mischpult import Asset, Clip, Mixer, Track, load_project, save_project


class SchnittTests(unittest.TestCase):
    def test_empty_formats_survive_save_without_wav_placeholders(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"leer.songstudio"
            save_project(path,[Track.empty("Mikro",1),Track.empty("Keys",2)])
            with ZipFile(path) as archive:
                self.assertEqual(archive.namelist(),["projekt.json"])
            self.assertEqual([(t.name,t.channels,t.clips) for t in load_project(path)],
                             [("Mikro",1,()),("Keys",2,())])

    def setUp(self):
        samples = np.arange(1,21,dtype="float32")[:,None]/100
        self.take = Track(Asset(samples),"Piano","Keyboard",16,start=2,offset=4)
        self.empty = self.take.with_clips(())

    def test_cut_and_insert_restore_original_samples_and_gaps(self):
        other = self.take.with_clips([Clip(self.take.asset,5,11,8)])
        before = (self.take,other)
        copied = schnitt.copy_range(before,(0,1),2,12)
        cut = [schnitt.splice(t,2,12) for t in before]
        after,rows = schnitt.paste(cut,(0,1),2,2,copied)
        self.assertEqual(rows,(0,1))
        for old,new in zip(before,after):
            np.testing.assert_array_equal(Mixer().render([old])[0], Mixer().render([new])[0])

    def test_gap_and_split(self):
        divided = schnitt.split(self.take,(7,10))
        self.assertEqual([(c.offset,c.end) for c in divided.clips],[(4,7),(7,10),(10,18)])
        self.assertIs(schnitt.move_clip(divided,1,100),divided)
        gap = schnitt.splice(self.take,7,10,length=3)
        audio = Mixer().render([gap])[0]
        self.assertTrue(np.all(audio[7:10]==0))
        self.assertEqual(len(audio),18)
        moved = schnitt.move_clip(gap,1,8)
        self.assertEqual(moved.clips[1].offset,8)
        self.assertIs(moved.clips[1].asset,self.take.asset)

    def test_duplicate_of_complete_take_adds_both_lanes_to_mix(self):
        mixer = Mixer()
        single,_ = mixer.render([self.take])
        doubled,_ = mixer.render([self.take,self.take])
        np.testing.assert_array_equal(doubled,2*single)

    def test_empty_and_multichannel_paste(self):
        stereo = Track(Asset(np.full((8,2),(.1,.2),dtype="float32")), "Stereo","Beat",8)
        clipboard = schnitt.copy_range([self.take,stereo],(0,1),0,18)
        lanes,rows = schnitt.paste([],(),3,3,clipboard)
        self.assertEqual(rows,(0,1))
        np.testing.assert_array_equal(Mixer().render(lanes)[0][3:],Mixer().render([self.take,stereo])[0])
        single = schnitt.copy_range([stereo],(0,),0,8)
        replaced,_ = schnitt.paste(lanes,(0,1),0,30,single)
        for lane in replaced:
            np.testing.assert_array_equal(Mixer().render([lane])[0],stereo.clip)

    def test_shared_originals_and_empty_lane_survive_save(self):
        lanes = [schnitt.split(self.take,(9,)),self.empty,self.take]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"test.songstudio"
            save_project(path,lanes)
            with ZipFile(path) as archive:
                self.assertEqual(len([s for s in archive.namelist() if s.endswith(".wav")]),1)
            loaded = load_project(path)
        self.assertEqual(loaded[1].clips,())
        self.assertIs(loaded[0].clips[1].asset,loaded[2].asset)
        self.assertEqual(len(loaded[0].clips),2)
        np.testing.assert_array_equal(Mixer().render(lanes)[0],Mixer().render(loaded)[0])

    def test_older_project_formats(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"source.songstudio"
            old = Path(folder)/"old.songstudio"
            save_project(path,[self.take])
            with ZipFile(path) as archive:
                data = archive.read("spuren/0.wav")
                lane = json.loads(archive.read("projekt.json"))["tracks"][0]
            lane.update(lane.pop("clips")[0])
            for version in (2,1):
                if version == 1:
                    del lane["tuning_mode"]
                with ZipFile(old,"w") as archive:
                    archive.writestr("spuren/0.wav",data)
                    archive.writestr("projekt.json",json.dumps(dict(version=version,tracks=[lane])))
                loaded, = load_project(old)
                self.assertEqual(loaded.tuning_mode,"scale" if version==1 else "music")
                np.testing.assert_array_equal(loaded.clip,self.take.clip)
