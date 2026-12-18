"use strict";
// Projektmodell und Schnittoperationen. Clips verweisen auf unveränderte Aufnahmen,
// genau wie in Studioquelle/schnitt.py. Alle Positionen sind Samples bei 44,1 kHz.
(function (root) {
  const RATE = 44100;
  const ROLES = ["Beat", "Gesang", "Keyboard", "Melodievorlage"];
  const BASSES = ["Bass", "808", "E-Bass", "Pick-Bass"];
  const MELODIES = ["E-Piano", "Wurli", "Gitarre", "Pluck", "Fläche"];
  const SOUNDS = BASSES.concat(MELODIES);
  const DEFAULT_TIMBRE = [55, 40, 22];
  const LOW = 24, HIGH = 96;
  const NAMES = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "B", "H"];
  let counter = 0;

  function uid(prefix) {
    counter += 1;
    return prefix + Date.now().toString(36) + counter.toString(36) + Math.random().toString(36).slice(2, 7);
  }

  function noteName(pitch) {
    return NAMES[pitch % 12] + (Math.floor(pitch / 12) - 1);
  }

  function makeTrack(fields) {
    return Object.assign({
      id: uid("t"), name: "Spur", role: "Gesang", gain: 0, mute: false, solo: false, channels: 1,
      clips: [], instrument: "", bpm: 120, timbre: DEFAULT_TIMBRE.slice(), notes: [], extra: {},
    }, fields);
  }

  const clipEnd = c => c.offset + c.stop - c.start;
  const byOffset = (a, b) => a.offset - b.offset;
  const byStart = (a, b) => a[0] - b[0] || a[2] - b[2] || a[1] - b[1];

  /** Intersect with [left, right) and translate onto the destination timeline. */
  function section(clips, left, right, shift = 0) {
    const out = [];
    for (const c of clips) {
      const lo = Math.max(left, c.offset);
      const hi = right == null ? clipEnd(c) : Math.min(right, clipEnd(c));
      if (lo < hi) {
        out.push(Object.assign({}, c, { start: c.start + lo - c.offset, stop: c.start + hi - c.offset, offset: lo + shift }));
      }
    }
    return out;
  }

  /** Notes are [start, end, pitch, velocity]. They are cut at the range edges like clips. */
  function noteSection(notes, left, right, shift = 0) {
    const out = [];
    for (const [s, e, p, v] of notes) {
      const lo = Math.max(left, s), hi = right == null ? e : Math.min(right, e);
      if (lo < hi) out.push([lo + shift, hi + shift, p, v]);
    }
    return out;
  }

  const barOf = track => Math.round(RATE * 240 / (track.bpm || 120));

  /**
   * Group notes into clips like audio clips, as in Studioquelle/instrumente.py: [start, end].
   * A note belongs to the clip it starts in, which grows to hold it. Other notes get
   * whole bars that never reach into a neighbouring clip. Clips without notes vanish.
   */
  function noteBlocks(notes, blocks, bar) {
    const spans = blocks.filter(b => b[0] < b[1]).map(b => [b[0], b[1], []]).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    const fresh = [];
    for (const n of notes.slice().sort(byStart)) {
      let k = -1;
      for (let i = 0; i < spans.length && spans[i][0] <= n[0]; i++) k = i;
      if (k >= 0 && n[0] < spans[k][1]) { spans[k][2].push(n); continue; }
      const lo = Math.max(Math.floor(n[0] / bar) * bar, k >= 0 ? spans[k][1] : 0);
      let hi = Math.ceil(n[1] / bar) * bar;
      if (k + 1 < spans.length) hi = Math.min(hi, spans[k + 1][0]);
      hi = Math.max(hi, n[1]);
      const last = fresh[fresh.length - 1];
      if (last && lo <= last[1]) { last[1] = Math.max(last[1], hi); last[2].push(n); }
      else fresh.push([lo, hi, [n]]);
    }
    const merged = [];
    for (const [lo, start, group] of spans.concat(fresh).sort((a, b) => a[0] - b[0] || a[1] - b[1])) {
      if (!group.length) continue;
      const hi = Math.max(start, ...group.map(n => n[1]));
      const last = merged[merged.length - 1];
      if (last && lo < last[1]) { last[1] = Math.max(last[1], hi); last[2].push(...group); }
      else merged.push([lo, hi, group.slice()]);
    }
    return merged.map(([lo, hi]) => [lo, hi]);
  }

  /** A note clip has no recording. Its edges frame the notes like an audio clip. */
  function noteClip(lo, hi) {
    return { asset: null, start: 0, stop: hi - lo, offset: lo, name: "" };
  }

  function withContent(track, clips, notes) {
    if (!track.instrument) return Object.assign({}, track, { clips: clips.slice().sort(byOffset), notes: [] });
    notes = notes.slice().sort(byStart);
    const blocks = noteBlocks(notes, clips.map(c => [c.offset, clipEnd(c)]), barOf(track));
    return Object.assign({}, track, { clips: blocks.map(([lo, hi]) => noteClip(lo, hi)), notes });
  }

  /** Change the tempo of a note track. Notes and clip edges keep their beat. */
  function retimeTrack(track, bpm) {
    const ratio = track.bpm / bpm;
    const clips = track.clips.map(c => noteClip(Math.round(c.offset * ratio), Math.round(clipEnd(c) * ratio)));
    return withContent(Object.assign({}, track, { bpm }), clips, retime(track.notes, track.bpm, bpm));
  }

  function lane(track, left, right, shift) {
    return withContent(track, section(track.clips, left, right, shift), noteSection(track.notes, left, right, shift));
  }

  function copyRange(tracks, rows, left, right) {
    return { length: right - left, lanes: rows.map(i => lane(tracks[i], left, right, -left)) };
  }

  function splice(track, left, right, insert, length = 0) {
    const shift = left + length - right;
    const clips = section(track.clips, 0, left)
      .concat((insert ? insert.clips : []).map(c => Object.assign({}, c, { offset: c.offset + left })))
      .concat(section(track.clips, right, null, shift));
    const notes = noteSection(track.notes, 0, left)
      .concat((insert ? insert.notes : []).map(n => [n[0] + left, n[1] + left, n[2], n[3]]))
      .concat(noteSection(track.notes, right, null, shift));
    return withContent(track, clips, notes);
  }

  function split(track, positions) {
    const clips = [];
    for (const c of track.clips) {
      const cuts = Array.from(new Set(positions.filter(p => c.offset < p && p < clipEnd(c)))).sort((a, b) => a - b);
      const bounds = [c.offset].concat(cuts, [clipEnd(c)]);
      for (let i = 0; i + 1 < bounds.length; i++) clips.push(...section([c], bounds[i], bounds[i + 1]));
    }
    const notes = [];
    for (const n of track.notes) {
      const cuts = positions.filter(p => n[0] < p && p < n[1]).sort((a, b) => a - b);
      const bounds = [n[0]].concat(cuts, [n[1]]);
      for (let i = 0; i + 1 < bounds.length; i++) notes.push([bounds[i], bounds[i + 1], n[2], n[3]]);
    }
    return withContent(track, clips, notes);
  }

  function trim(track, left, right) {
    return lane(track, left, right, 0);
  }

  /** Move one clip, but never over its neighbours. */
  function moveClip(track, index, offset) {
    const clips = track.clips.slice();
    const c = clips[index];
    offset = Math.max(index ? clipEnd(clips[index - 1]) : 0, offset);
    if (index + 1 < clips.length) offset = Math.min(offset, clips[index + 1].offset - (c.stop - c.start));
    offset = Math.round(offset);
    clips[index] = Object.assign({}, c, { offset });
    // The notes of a note clip travel with it.
    const lo = c.offset, hi = clipEnd(c), delta = offset - c.offset;
    const notes = track.notes.map(n => (n[0] >= lo && n[0] < hi ? [n[0] + delta, n[1] + delta, n[2], n[3]] : n));
    return withContent(track, clips, notes);
  }

  function shiftTrack(track, delta) {
    const first = Math.min(...track.clips.map(c => c.offset), ...track.notes.map(n => n[0]), Infinity);
    if (first === Infinity) return track;
    delta = Math.round(Math.max(-first, delta));
    return withContent(track, track.clips.map(c => Object.assign({}, c, { offset: c.offset + delta })),
      track.notes.map(n => [n[0] + delta, n[1] + delta, n[2], n[3]]));
  }

  function paste(tracks, rows, left, right, clipboard) {
    tracks = tracks.slice();
    let targets = rows.slice();
    let sources = clipboard.lanes;
    if (sources.length === 1 && targets.length) {
      sources = targets.map(() => sources[0]);
    } else if (targets.length > 1 && targets.length !== sources.length) {
      throw new Error("Wähle eine Zielspur oder genauso viele Spuren wie beim Kopieren.");
    }
    if (targets.length === 1 && sources.length > 1) {
      targets = [];
      for (let i = rows[0]; i < Math.min(tracks.length, rows[0] + sources.length); i++) targets.push(i);
    }
    const filled = [];
    sources.forEach((source, n) => {
      let i = n < targets.length ? targets[n] : tracks.length;
      // Notes and recordings cannot share a track. Keep both on their own.
      if (i === tracks.length || Boolean(tracks[i].instrument) !== Boolean(source.instrument)) {
        i = tracks.length;
        const names = new Set(tracks.map(t => t.name));
        let name = source.name + " (Kopie)";
        for (let k = 2; names.has(name); k++) name = `${source.name} (Kopie ${k})`;
        tracks.push(Object.assign({}, source, { id: uid("t"), name, clips: [], notes: [], mute: false, solo: false }));
      }
      tracks[i] = splice(tracks[i], left, right, source, clipboard.length);
      filled.push(i);
    });
    return { tracks, rows: filled };
  }

  function trackEnd(t) {
    let end = 0;
    for (const c of t.clips) end = Math.max(end, clipEnd(c));
    for (const n of t.notes) end = Math.max(end, n[1]);
    return end;
  }

  function trackStart(t) {
    const first = Math.min(...t.clips.map(c => c.offset), ...t.notes.map(n => n[0]), Infinity);
    return first === Infinity ? 0 : first;
  }

  function duration(tracks) {
    return tracks.reduce((end, t) => Math.max(end, trackEnd(t)), 0);
  }

  /** Clip edges for snapping, sorted. */
  function edges(tracks) {
    const set = new Set();
    for (const t of tracks) {
      for (const c of t.clips) { set.add(c.offset); set.add(clipEnd(c)); }
    }
    return Array.from(set).sort((a, b) => a - b);
  }

  /** Keep every boundary on the grid of the new tempo. */
  function retime(notes, oldBpm, newBpm) {
    return notes.map(([s, e, p, v]) => {
      const start = Math.round(s * oldBpm / newBpm);
      return [start, Math.max(start + 1, Math.round(e * oldBpm / newBpm)), p, v];
    });
  }

  function sameContent(a, b) {
    if (a.length !== b.length) return false;
    for (let i = 0; i < a.length; i++) {
      if (a[i] !== b[i] && JSON.stringify(a[i]) !== JSON.stringify(b[i])) return false;
    }
    return true;
  }

  function audible(tracks) {
    const solo = tracks.some(t => t.solo);
    return tracks.filter(t => (solo ? t.solo : !t.mute));
  }

  const api = {
    RATE, ROLES, BASSES, MELODIES, SOUNDS, DEFAULT_TIMBRE, LOW, HIGH, uid, noteName, makeTrack, clipEnd,
    section, noteSection, copyRange, splice, split, trim, moveClip, shiftTrack, paste, trackEnd,
    trackStart, duration, edges, retime, sameContent, audible, withContent, noteBlocks, retimeTrack, barOf,
  };
  root.SW = root.SW || {};
  root.SW.model = api;
  if (typeof module !== "undefined") module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
