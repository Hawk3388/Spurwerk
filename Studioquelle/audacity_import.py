"""Import gespeicherter Audacity-Projekte in die Songstudio-Zeitleiste."""
from contextlib import closing
from dataclasses import replace
from fractions import Fraction
import io
import math
from pathlib import Path
import re
import sqlite3
import struct
import xml.etree.ElementTree as ET

import numpy as np
import soundfile as sf
from scipy import signal

from mischpult import Asset, Clip, RATE, Track, resample


def decode_catalog(dictionary, document):
    """Read Audacity's typed binary XML, including nested name dictionaries."""
    if not isinstance(dictionary, (bytes, bytearray)) or not isinstance(document, (bytes, bytearray)):
        raise ValueError("Im Audacity-Projekt fehlt der gespeicherte Projektkatalog.")
    stream = io.BytesIO(dictionary + document)
    end = len(dictionary) + len(document)
    names, scopes, elements = {}, [], []
    root = None
    encoding = None
    numbers = {4:"i", 5:"B", 6:"i", 7:"q", 8:"I", 9:"f", 10:"d"}

    def read(n):
        if n < 0:
            raise ValueError("Negative Feldlänge im Audacity-Projektkatalog.")
        data = stream.read(n)
        if len(data) != n:
            raise ValueError("Der Audacity-Projektkatalog ist unvollständig. Bitte prüfe die Dateikopie.")
        return data

    def number(fmt):
        return struct.unpack("<"+fmt,read(struct.calcsize("<"+fmt)))[0]

    def skip_payload():
        length = number("i")
        if length < 0 or length > end - stream.tell():
            raise ValueError("Ungültige Feldlänge im Audacity-Projektkatalog.")
        stream.seek(length, io.SEEK_CUR)

    def string(length):
        if encoding is None:
            raise ValueError("Im Audacity-Projekt fehlt die Zeichenkodierung.")
        return read(length).decode(encoding)

    while token := stream.read(1):
        kind = token[0]
        if kind == 0:
            encoding = {1:"utf-8",2:"utf-16-le",4:"utf-32-le"}.get(number("B"))
            if encoding is None:
                raise ValueError("Unbekannte Zeichenkodierung im Audacity-Projekt.")
        elif kind == 15:
            key = number("H")
            names[key] = string(number("H"))
        elif kind == 13:
            scopes.append((names, encoding))
            names = {}
        elif kind == 14:
            if not scopes:
                raise ValueError("Ungültiges Wörterbuchende im Audacity-Projekt.")
            names, encoding = scopes.pop()
        elif kind in (11,12):
            skip_payload()  # XML preamble and text, outside the audio attributes
        elif kind in (1,2,3,16) or kind in numbers:
            name = names.get(number("H"))
            if name is None or (kind != 1 and not elements):
                raise ValueError("Ungültiger Feldverweis im Audacity-Projektkatalog.")
            if kind == 1:
                node = ET.Element(name)
                if elements:
                    elements[-1].append(node)
                elif root is None:
                    root = node
                else:
                    raise ValueError("Mehrere Projekte im Katalog")
                elements.append(node)
            elif kind == 2:
                if elements.pop().tag != name:
                    raise ValueError("Ungültiges Elementende")
            elif kind == 3:
                elements[-1].set(name,string(number("i")))
            elif kind == 16:
                # Audacity 4 FT_Blob (e.g. thumbnail/data) is binary metadata.
                # Audio samples live separately in the sampleblocks table.
                skip_payload()
            else:
                elements[-1].set(name,str(number(numbers[kind])))
                if kind in (9,10):
                    read(4)  # stored display precision
        else:
            raise ValueError(f"Unbekannter Katalogeintrag {kind} an Byte {stream.tell()-1}. "
                             "Bitte prüfe, ob die Datei vollständig und Songstudio aktuell ist.")
    if elements or scopes or root is None or root.tag != "project":
        raise ValueError("Unvollständiger Projektkatalog")
    return root


def block_plan(sequence):
    """Block references, in sample order; early AUP3 catalogs omit block lengths."""
    size = int(sequence.attrib["numsamples"])
    blocks = sequence.findall("waveblock")
    starts = [int(block.attrib["start"]) for block in blocks] + [size]
    if starts[0] != 0:
        raise ValueError("Die Blockfolge beginnt nicht bei Sample 0.")
    parts = []
    for i, block in enumerate(blocks):
        length = starts[i+1]-starts[i]
        if length <= 0 or int(block.get("length",length)) != length:
            raise ValueError("Ungültige Blockgrenzen im Audacity-Projekt.")
        if "blockid" in block.attrib:
            source = int(block.attrib["blockid"])
        elif len(block)==1 and block[0].tag == "simpleblockfile":
            source = block[0].attrib["filename"]
        elif len(block)==1 and block[0].tag == "silentblockfile":
            source = -length
        else:
            raise ValueError("Dieses Projekt verweist auf externe Audiodateien. Bitte zuerst in Audacity als eigenständiges Projekt speichern.")
        parts.append((source,length))
    return tuple(parts)


def database_block(db, source, length):
    if not isinstance(source,int):
        raise ValueError("Ungültiger Datenbankblock.")
    row = db.execute("SELECT sampleformat,samples FROM sampleblocks WHERE blockid=?", (source,)).fetchone()
    if row is None:
        raise ValueError(f"Audioblock {source} fehlt im Audacity-Projekt.")
    formats = {0x20001:("<i2",32768), 0x40001:("<i4",8388608), 0x4000f:("<f4",1)}
    if row[0] not in formats:
        raise ValueError(f"Unbekanntes Audacity-Sampleformat {row[0]}.")
    dtype,scale = formats[row[0]]
    if not isinstance(row[1], bytes) or len(row[1]) != length * np.dtype(dtype).itemsize:
        raise ValueError(f"Audioblock {source} ist unvollständig oder hat eine unerwartete Länge. Bitte prüfe die Dateikopie.")
    samples = np.frombuffer(row[1],dtype=dtype)
    return samples if scale==1 else samples.astype("float32") / np.float32(scale)


def local_child(folder, name):
    path = (folder/name).resolve()
    if not name or Path(name).name != name or ":" in name or not path.is_relative_to(folder) or path==folder:
        raise ValueError("Ungültiger Dateiname im Audacity-Projekt.")
    return path


def legacy_block(folder, source, length):
    if not isinstance(source,str):
        raise ValueError("Ungültiger Audiodateiverweis im AUP-Projekt.")
    path = local_child(folder,source)
    if not path.is_file():
        path = (folder/source[:3]/("d"+source[3:5])/source).resolve()
    if not path.is_relative_to(folder) or not path.is_file():
        raise ValueError(f"Audiodatei {source} fehlt. Die .aup-Datei benötigt ihren zugehörigen _data-Ordner.")
    with sf.SoundFile(path) as audio:
        if audio.channels != 1 or len(audio) != length:
            raise ValueError(f"Ungültiger Audioblock in {source}.")
        return audio.read(dtype="float32")


def stretch_audio(audio, target):
    """Waveform-similarity overlap-add. Use one alignment for both stereo channels."""
    hop = min(512,len(audio)//4,target//4)
    if hop<4:
        return signal.resample(audio,target,axis=0).astype("float32")
    padded = np.pad(audio,((0,2*hop),(0,0)))
    guide = padded[:,int(np.argmax(np.max(np.abs(audio),axis=0)))]
    out = np.zeros((target+2*hop,audio.shape[1]),dtype="float32")
    out[:2*hop] = padded[:2*hop]
    fade = (np.arange(hop,dtype="float32")/hop)[:,None]
    previous = 0
    for pos in range(hop,target,hop):
        expected = round(pos*len(audio)/target)
        lo,hi = max(0,expected-hop//2), min(len(audio)-1,expected+hop//2)
        search = guide[lo:hi+hop]
        ref = guide[previous+hop:previous+2*hop]
        corr = signal.correlate(search,ref,mode="valid",method="auto")
        power = np.r_[0,np.cumsum(search.astype("float64")**2)]
        scores = corr/np.sqrt(np.maximum(1e-14,power[hop:]-power[:-hop]))
        match = lo+int(np.argmax(scores)) if np.any(ref) else min(expected,hi)
        block = padded[match:match+2*hop]
        out[pos:pos+hop] *= 1-fade
        out[pos:pos+hop] += block[:hop]*fade
        out[pos+hop:pos+2*hop] = block[hop:]
        previous = match
    return out[:target]


def audio_asset(plans, rate, levels, ratio, cents, read_block):
    lengths = [sum(n for _,n in plan) for plan in plans]
    if len(set(lengths)) != 1 or not lengths[0]:
        raise ValueError("Die Kanäle des Clips haben unterschiedliche oder ungültige Längen.")
    audio = np.empty((lengths[0],len(plans)),dtype="float32")
    for channel,plan in enumerate(plans):
        start = 0
        for source,n in plan:
            if isinstance(source,int) and source <= 0:
                if -source != n:
                    raise ValueError("Ungültige Länge eines Stilleblocks.")
                audio[start:start+n,channel] = 0
            else:
                audio[start:start+n,channel] = read_block(source,n)
            start += n
    if len(plans)==1 and len(levels)==2:
        audio = np.repeat(audio,2,axis=1)
    if any(v!=1 for v in levels):
        audio *= np.asarray(levels,dtype="float32")
    audio = resample(audio,rate,RATE)
    target = max(1,round(lengths[0]*RATE*ratio/rate))
    if cents:
        factor = Fraction(2**(-cents/1200)).limit_denominator(1024)
        audio = signal.resample_poly(audio,factor.numerator,factor.denominator,axis=0)
    if cents or not math.isclose(ratio,1,rel_tol=1e-8):
        audio = stretch_audio(audio,target)
    return Asset(audio)


def clip_layout(track):
    clips = track.findall("waveclip")
    if not clips and track.find("sequence") is not None:
        clips = [track]  # 1.2 projects store the sequence directly on the track.
    def layout(node):
        sequence = node.find("sequence")
        if sequence is None:
            raise ValueError("Ein Audacity-Clip enthält keine Samplefolge.")
        return (float(node.get("offset",0)),float(node.get("trimLeft",0)),float(node.get("trimRight",0)),
                int(sequence.attrib["numsamples"]))
    return sorted(((layout(node),node) for node in clips),key=lambda item:item[0])


def make_clip(group,rate,levels,tempo,assets,read_block):
    (offset,trim_l,trim_r,count),node = group[0]
    if not count:
        return None
    raw_tempo = float(node.get("rawAudioTempo",0))
    # Audacity 4 can keep a clip at its own tempo when the project tempo changes.
    clip_tempo = float(node.get("clipTempo", tempo if int(node.get("clipStretchToMatchTempo", 1)) else 0))
    ratio = float(node.get("clipStretchRatio",1)) * (raw_tempo/clip_tempo if raw_tempo and clip_tempo else 1)
    cents = int(node.get("centShift",0))
    if not math.isfinite(ratio) or ratio<=0 or abs(cents)>4800:
        raise ValueError("Ungültige Tempo- oder Tonhöhendaten im Clip.")
    start = round(trim_l*RATE)
    pos = round((offset+trim_l)*RATE)
    length = round((offset+count*ratio/rate-trim_r)*RATE)-pos
    if min(trim_l,trim_r)<0 or length < -1:
        raise ValueError("Ungültige Schnittgrenzen im Audacity-Projekt.")
    plans = tuple(block_plan(n.find("sequence")) for _,n in group)
    key = (plans,rate,levels,ratio,cents)
    if key not in assets:
        assets[key] = audio_asset(plans,rate,levels,ratio,cents,read_block)
    asset = assets[key]
    stop = min(len(asset.samples),start+length)
    if stop>start:
        return Clip(asset,start,stop,pos,node.get("name",""))
    return None


def assign_export_roles(tracks):
    """Recognize the instrumental / original vocal / recorded take layout of a dub project."""
    instrumental = re.compile(r"(?<![^\W_])(?:instrumental|karaoke|backing track|beat)(?![^\W_])", re.I)
    voice = re.compile(r"(?<![^\W_])(?:vocals?|vox|gesang|stimme|rap|acapella|aufnahme|take)(?![^\W_])", re.I)
    instrument = re.compile(r"drum|bass|piano|gitar|guitar|keyboard|synth|keys|percussion|strings|musik|instrumental|beat|backing track|karaoke|stereomix", re.I)
    original = re.compile(r"(?:original[ _-]*(?:stimme|gesang|vocals?)|referenz|melodievorlage)", re.I)
    stem = re.compile(r"^(.*?)[ _-]*[([](instrumental|vocals?)[)\]]$", re.I)
    pairs = [stem.fullmatch(t.name.strip()) for t in tracks]
    songs = {m[1].casefold() for m in pairs if m and m[2].casefold() == "instrumental"}
    paired = {t for t, m in zip(tracks, pairs) if m and m[2].casefold().startswith("vocal") and m[1].casefold() in songs}
    guides = {t for t in tracks if original.search(t.name) or (t.mute and re.fullmatch(r"vocals?|acapella", t.name.strip(), re.I))}
    has_backing = any(instrumental.search(t.name) for t in tracks)
    takes = set()
    for t in tracks:
        if t in paired or t in guides or instrument.search(t.name):
            continue
        recorded = re.fullmatch(r"(?:audio(?:spur| track)?|spur|track)[ _-]*\d*", t.name.strip(), re.I)
        if (voice.search(t.name) or (recorded and (t.channels == 1 or has_backing))
                or (paired and " - " not in t.name and all(not stem.fullmatch(c.name) for c in t.clips))):
            takes.add(t)
    if any(not t.mute and t.clips for t in takes):
        guides |= {t for t in paired if not t.solo}
    else:
        guides = {t for t in guides if t.mute or t.name.casefold() == "melodievorlage"}
    result = []
    for t in tracks:
        if t in guides:
            t = replace(t, role="Melodievorlage", mute=False, solo=False)
        elif t in takes:
            t = replace(t, role="Gesang", auto_mix=True, import_gain=t.gain)
        result.append(t)
    return result


def import_tracks(project, read_block):
    if project.tag not in ("project","audacityproject"):
        raise ValueError("Die Datei enthält kein Audacity-Projekt.")
    if project.find("import") is not None:
        raise ValueError("Diese AUP-Datei verwendet komprimierte externe Medien. Bitte in Audacity als AUP3 speichern.")
    notes = set()
    if any(project.find(tag) is not None for tag in ("labeltrack","notetrack","timetrack")):
        notes.add("Übernommen wurden die Audiospuren. Text-, MIDI- und Zeitspuren bleiben im Original.")
    if project.find(".//effect") is not None or project.find(".//controlpoint") is not None:
        notes.add("Audacity-Echtzeiteffekte und Lautstärkehüllkurven bleiben im Original.")
    assets = {}
    tracks = []
    empty = Asset(np.zeros((1,1),dtype="float32"))
    tempo = float(project.get("time_signature_tempo",0))
    channels = iter(project.findall("wavetrack"))
    for left in channels:
        layouts = [clip_layout(left)]
        if int(left.get("linked",0)):
            right = next(channels,None)
            if right is None or int(right.get("linked",0)):
                raise ValueError("Der zweite Kanal einer Stereospur fehlt.")
            layouts.append(clip_layout(right))
            if (float(left.attrib["rate"])!=float(right.attrib["rate"]) or
                    [k for k,_ in layouts[0]] != [k for k,_ in layouts[1]]):
                raise ValueError("Diese alte Stereospur hat unterschiedlich geschnittene Kanäle. Bitte in Audacity in zwei Monospuren aufteilen und erneut speichern.")
        rate = float(left.attrib["rate"])
        if not rate.is_integer() or not 1 <= rate <= 768000:
            raise ValueError("Nicht unterstützte Abtastrate der Audiospur.")
        rate = int(rate)
        name = left.get("name") or f"Audiospur {len(tracks)+1}"
        role = "Gesang" if any(word in name.casefold() for word in ("vocal","gesang","stimme")) else "Beat"
        gain = float(left.get("gain",1))
        pan = float(left.get("pan",0))
        if not math.isfinite(gain) or gain<0 or not -1<=pan<=1:
            raise ValueError("Ungültiger Spurpegel oder Panoramawert.")
        db = min(24,max(-60,20*math.log10(gain))) if gain else 0
        rest = gain/10**(db/20) if db in (24,-60) else 1
        levels = (rest*min(1,1-pan),rest*min(1,1+pan)) if pan or len(layouts)==2 else (rest,)
        clips = []
        for group in zip(*layouts):
            clip = make_clip(group,rate,levels,tempo,assets,read_block)
            if clip is not None:
                clips.append(clip)
        clips.sort(key=lambda c:c.offset)
        for i in range(1,len(clips)):
            overlap = clips[i-1].end-clips[i].offset
            if overlap>1:
                raise ValueError(f"Überlappende Clips in „{name}“. Bitte in Audacity auf getrennte Spuren legen.")
            if overlap==1:
                clips[i-1] = replace(clips[i-1],stop=clips[i-1].stop-1)
        lane = Track(empty,name,role,0,channels=len(layouts),gain=db,mute=(gain==0 or bool(int(left.get("mute",0)))),solo=bool(int(left.get("solo",0))),
                     tune=False,clarity=False,balance=False)
        tracks.append(lane.with_clips(c for c in clips if c.stop>c.start))
    if not tracks and any(child.tag not in ("tags", "effects", "thumbnail") for child in project):
        raise ValueError("Das Audacity-Projekt enthält keine Audiospuren.")
    first = min((c.offset for t in tracks for c in t.clips),default=0)
    if first < 0:
        tracks = [t.with_clips(replace(c,offset=c.offset-first) for c in t.clips) for t in tracks]
        notes.add("Der früheste Clip lag vor null. Alle Spuren wurden gemeinsam auf den Projektanfang verschoben.")
    return assign_export_roles(tracks), sorted(notes)


def load_audacity(path):
    path = Path(path).resolve()
    try:
        if path.suffix.lower()==".aup":
            root = ET.parse(path).getroot()
            for node in root.iter():
                node.tag = node.tag.rsplit("}",1)[-1]
            folder = local_child(path.parent,root.get("projname") or path.stem+"_data")
            return import_tracks(root,lambda source,n:legacy_block(folder,source,n))
        wal = Path(str(path)+"-wal")
        live = wal.exists() and wal.stat().st_size>0
        stamp = path.stat().st_mtime_ns
        # A closed WAL-mode database can otherwise acquire empty SQLite sidecars.
        uri = path.as_uri() + ("?mode=ro" if live else "?mode=ro&immutable=1")
        with closing(sqlite3.connect(uri,uri=True)) as db:
            db.execute("BEGIN")
            row = db.execute("SELECT dict,doc FROM project WHERE id=1").fetchone()
            if row is None:
                raise ValueError("Kein gespeicherter Projektstand. Bitte das Projekt zuerst in Audacity wiederherstellen und speichern.")
            root = decode_catalog(*row)
            result = import_tracks(root,lambda source,n:database_block(db,source,n))
        if not live and (stamp!=path.stat().st_mtime_ns or wal.exists() and wal.stat().st_size):
            raise ValueError("Audacity hat das Projekt während des Lesens geändert. Bitte nach dem Speichern erneut öffnen.")
        return result
    except sqlite3.DatabaseError as exc:
        if "no such table: project" in str(exc):
            raise ValueError("Die Datei enthält keinen Audacity-Projektkatalog. Bitte öffne eine vollständige .aup4- oder .aup3-Datei.") from exc
        if "no such table: sampleblocks" in str(exc):
            raise ValueError("In der Audacity-Datei fehlen die Audioblöcke. Bitte kopiere das vollständige Projekt erneut.") from exc
        if getattr(exc, "sqlite_errorcode", None) in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
            raise ValueError("Die Audacity-Projektdatei ist beschädigt oder unvollständig. Bitte öffne eine intakte Kopie oder speichere das Projekt in Audacity erneut.") from exc
        raise ValueError(f"Die Audacity-Projektdaten konnten nicht gelesen werden. {exc}") from exc
    except (ET.ParseError, KeyError, IndexError, TypeError, struct.error, UnicodeError, OverflowError) as exc:
        raise ValueError("Die Audacity-Projektstruktur ist unvollständig oder wird nicht unterstützt.") from exc
