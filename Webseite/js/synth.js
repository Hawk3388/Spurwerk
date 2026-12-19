"use strict";
// Klänge für Notenspuren. Die Synthesizer folgen Studioquelle/synth.py, die Aufnahmeklänge
// der Desktop-App (E-Piano, Wurli, Gitarre, E-Bass, Pick-Bass) werden hier nachgebildet.
(function (root) {
  const M = root.SW.model;
  const RATE = M.RATE;
  const shapes = new WeakMap();
  const noises = new WeakMap();
  const rooms = new WeakMap();
  const renders = new Map();
  const sampleBuffers = new Map();
  let lookup = () => null;

  const hzOf = pitch => 440 * Math.pow(2, (pitch - 69) / 12);
  const opened = (bright, vel) => Math.pow(2, (bright - 55) / 20 + (vel - 96) / 42);
  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

  /** Release in seconds for each sound, scaled by "Ausklang" (0 to 100, default 40). */
  function release(sound, timbre) {
    // Same curve as Studioquelle/instrumente.synthesize for an imported sound.
    if (sound === M.CUSTOM) return .045 + 1.35 * Math.pow(timbre[1] / 100, 2);
    const base = { "Bass": .06, "808": .12, "E-Bass": .08, "Pick-Bass": .07, "E-Piano": .35, "Wurli": .25,
      "Gitarre": .3, "Pluck": .25, "Fläche": .9 }[sound] || .2;
    return base * Math.pow(2, (timbre[1] - 40) / 22);
  }

  function shaper(ctx, drive) {
    let cache = shapes.get(ctx);
    if (!cache) { cache = new Map(); shapes.set(ctx, cache); }
    const key = Math.round(drive * 100);
    if (!cache.has(key)) {
      const curve = new Float32Array(1025);
      const d = Math.max(.05, key / 100);
      for (let i = 0; i < curve.length; i++) {
        const x = (i / 512 - 1) * 2;
        curve[i] = Math.tanh(d * x) / Math.tanh(d * 2);
      }
      cache.set(key, curve);
    }
    const node = ctx.createWaveShaper();
    node.curve = cache.get(key);
    node.oversample = "2x";
    return node;
  }

  function noise(ctx) {
    if (!noises.has(ctx)) {
      const buffer = ctx.createBuffer(1, RATE / 2, RATE);
      const data = buffer.getChannelData(0);
      let seed = 12345;
      for (let i = 0; i < data.length; i++) {
        seed = (seed * 1103515245 + 12345) & 0x7fffffff;
        data[i] = seed / 0x3fffffff - 1;
      }
      noises.set(ctx, buffer);
    }
    return noises.get(ctx);
  }

  /** A short filtered noise burst. It gives the attack definition on small speakers. */
  function tick(ctx, out, when, low, high, decay, level) {
    const src = ctx.createBufferSource();
    src.buffer = noise(ctx);
    const band = ctx.createBiquadFilter();
    band.type = "bandpass";
    band.frequency.value = Math.sqrt(low * high);
    band.Q.value = Math.sqrt(low * high) / (high - low);
    const g = ctx.createGain();
    g.gain.setValueAtTime(level, when);
    g.gain.setTargetAtTime(0, when, decay);
    src.connect(band).connect(g).connect(out);
    src.start(when);
    src.stop(when + decay * 10);
  }

  function hollowWave(ctx) {
    const n = 64, real = new Float32Array(n), imag = new Float32Array(n);
    for (let k = 1; k < n; k++) imag[k] = (k % 2 ? 1 : .62) / k;
    return ctx.createPeriodicWave(real, imag);
  }

  /** Gain envelope: attack, exponential decay towards sustain, release at the note end. */
  function envelope(param, when, end, peak, attack, decay, sustain, rel) {
    param.setValueAtTime(0, when);
    param.linearRampToValueAtTime(peak, when + attack);
    param.setTargetAtTime(peak * sustain, when + attack, decay);
    const held = end - when - attack;
    const level = held > 0 ? peak * sustain + (peak - peak * sustain) * Math.exp(-held / decay) : peak;
    param.setValueAtTime(level, Math.max(end, when + attack));
    param.setTargetAtTime(0, Math.max(end, when + attack), rel / 4);
    return Math.max(end, when + attack) + rel * 1.6 + .02;
  }

  function osc(ctx, type, hz, cents) {
    const o = ctx.createOscillator();
    if (typeof type === "string") o.type = type; else o.setPeriodicWave(type);
    o.frequency.value = hz;
    o.detune.value = cents || 0;
    return o;
  }

  function pan(ctx, value) {
    if (ctx.createStereoPanner) {
      const p = ctx.createStereoPanner();
      p.pan.value = value;
      return p;
    }
    return ctx.createGain();
  }

  function pluck(ctx, out, hz, when, end, vel, timbre, rel) {
    const tone = opened(timbre[0], vel), key = Math.pow(hz / 261.6, .45);
    const f = ctx.createBiquadFilter();
    f.type = "lowpass"; f.Q.value = 1.6;
    const top = clamp(key * tone * (950 + 9500 + 1900), hz * 1.1, 18000);
    f.frequency.setValueAtTime(top, when);
    f.frequency.setTargetAtTime(clamp(key * tone * 2850, hz * 1.1, 18000), when, .085);
    f.frequency.setTargetAtTime(clamp(key * tone * 950, hz * 1.1, 18000), when + .2, .36);
    const vca = ctx.createGain();
    const stop = envelope(vca.gain, when, end, .17 * Math.pow(261.6 / hz, .12), .0008, .62 * Math.pow(261.6 / hz, .2) * .55, 0, rel);
    f.connect(vca).connect(out);
    for (const [cents, p, g] of [[0, 0, 1], [-7, -.85, .8], [7.6, .85, .8], [-12.5, 1, .5], [12.1, -1, .5]]) {
      const o = osc(ctx, "sawtooth", hz, cents), level = ctx.createGain();
      level.gain.value = g;
      o.connect(level).connect(pan(ctx, p)).connect(f);
      o.start(when); o.stop(stop);
    }
    const root = osc(ctx, "sine", hz), rg = ctx.createGain();
    envelope(rg.gain, when, end, .09, .0008, .34, 0, rel);
    root.connect(rg).connect(out);
    root.start(when); root.stop(stop);
    tick(ctx, out, when, 1800, 9000, .0022, .12 * Math.min(1.6, tone));
  }

  function pad(ctx, out, hz, when, end, vel, timbre, rel) {
    const tone = opened(timbre[0], vel), key = Math.sqrt(hz / 261.6);
    const f = ctx.createBiquadFilter();
    f.type = "lowpass"; f.Q.value = .75;
    const base = clamp(key * tone * 3000, hz * 1.1, 18000);
    f.frequency.setValueAtTime(clamp(key * tone * 1500, hz * 1.1, 18000), when);
    f.frequency.setTargetAtTime(base, when, .5);
    const lfo = osc(ctx, "sine", .19), depth = ctx.createGain();
    depth.gain.value = base * .13;
    lfo.connect(depth).connect(f.frequency);
    const vca = ctx.createGain();
    const stop = envelope(vca.gain, when, end, .13, .13, 1, 1, rel);
    f.connect(vca).connect(out);
    lfo.start(when); lfo.stop(stop);
    for (const [cents, p, g] of [[0, 0, .9], [-4.5, -.6, .65], [4.9, .6, .65], [-9.4, .9, .6], [9.1, -.9, .6], [-14.2, -1, .4], [14.6, 1, .4]]) {
      const o = osc(ctx, "sawtooth", hz, cents), level = ctx.createGain();
      level.gain.value = g;
      o.connect(level).connect(pan(ctx, p)).connect(f);
      o.start(when + (cents + 15) * .0004); o.stop(stop);
    }
    const s = osc(ctx, "sine", hz), sg = ctx.createGain();
    sg.gain.value = .22;
    s.connect(sg).connect(vca);
    s.start(when); s.stop(stop);
  }

  function bass(ctx, out, hz, when, end, vel, timbre, rel) {
    const tone = opened(timbre[0], vel);
    const f = ctx.createBiquadFilter();
    f.type = "lowpass"; f.Q.value = 1.35;
    const cutoff = clamp(tone * (430 + 5 * hz), hz * 1.2, 16000);
    f.frequency.setValueAtTime(clamp(cutoff * 4.2, hz * 1.2, 16000), when);
    f.frequency.setTargetAtTime(cutoff, when, .095);
    const mix = ctx.createGain();
    mix.gain.value = .5;
    const drive = shaper(ctx, 1.15);
    const vca = ctx.createGain();
    const stop = envelope(vca.gain, when, end, .3 * Math.pow(vel / 96, .7), .006, .12, .8, rel);
    const o = osc(ctx, hollowWave(ctx), hz), og = ctx.createGain();
    og.gain.value = .62 * 1.2;
    o.connect(og).connect(f).connect(mix);
    const s = osc(ctx, "sine", hz), sg = ctx.createGain();
    sg.gain.value = .6;
    s.connect(sg).connect(mix);
    mix.connect(drive).connect(vca).connect(out);
    o.start(when); s.start(when); o.stop(stop); s.stop(stop);
  }

  function sub808(ctx, out, hz, when, end, vel, timbre, rel) {
    const o = osc(ctx, "sine", hz);
    o.frequency.setValueAtTime(hz + Math.min(95, hz * 1.8), when);
    o.frequency.setTargetAtTime(hz, when, .021);
    const level = ctx.createGain();
    envelope(level.gain, when, end, 1, .0015, .72, 0, rel);
    const drive = (.9 + .048 * timbre[0]) * Math.pow(vel / 96, .8) * Math.min(1, Math.sqrt(330 / hz));
    const vca = ctx.createGain();
    vca.gain.value = .3;
    const pre = ctx.createGain();
    pre.gain.value = .5;
    o.connect(level).connect(pre).connect(shaper(ctx, drive)).connect(vca).connect(out);
    o.start(when); o.stop(Math.min(end, when + 4) + rel * 1.6 + .05);
    tick(ctx, out, when, 500, 4200, .0035, .07 * Math.sqrt(opened(timbre[0], vel)));
  }

  /** FM electric piano. The modulator decays faster than the tone, as on a struck tine. */
  function epiano(ctx, out, hz, when, end, vel, timbre, rel, wurli) {
    const tone = opened(timbre[0], vel);
    const carrier = osc(ctx, "sine", hz);
    const mod = osc(ctx, "sine", hz * (wurli ? 1 : 1.0006)), depth = ctx.createGain();
    const index = (wurli ? 2.4 : 1.3) * Math.min(2.5, tone) * Math.pow(261.6 / hz, .25);
    depth.gain.setValueAtTime(hz * index, when);
    depth.gain.setTargetAtTime(hz * index * (wurli ? .35 : .18), when, wurli ? .18 : .3);
    mod.connect(depth).connect(carrier.frequency);
    const bell = osc(ctx, "sine", hz * 14), bellDepth = ctx.createGain();
    bellDepth.gain.setValueAtTime(hz * (wurli ? .3 : .9) * Math.min(2, tone), when);
    bellDepth.gain.setTargetAtTime(0, when, .02);
    bell.connect(bellDepth).connect(carrier.frequency);
    const vca = ctx.createGain();
    const decay = (wurli ? 1.1 : 1.9) * Math.pow(261.6 / hz, .5);
    const stop = envelope(vca.gain, when, end, .2 * Math.pow(vel / 96, .9), .002, decay, wurli ? .05 : .08, rel);
    let chain = carrier.connect(vca);
    if (wurli) {
      const pre = ctx.createGain();
      pre.gain.value = 1.6;
      const post = ctx.createGain();
      post.gain.value = .36;
      chain = chain.connect(pre).connect(shaper(ctx, 1.4)).connect(post);
    }
    chain.connect(pan(ctx, clamp((Math.log2(hz / 261.6)) * .25, -.5, .5))).connect(out);
    for (const o of [carrier, mod, bell]) { o.start(when); o.stop(stop); }
  }

  /** Karplus-Strong string, computed directly into a buffer. */
  function string(ctx, out, hz, when, end, vel, timbre, rel, kind) {
    const tone = opened(timbre[0], vel);
    const held = end - when;
    const length = Math.ceil((held + rel * 2 + .05) * RATE);
    const buffer = ctx.createBuffer(1, length, RATE);
    const data = buffer.getChannelData(0);
    const period = RATE / hz;
    const n = Math.max(2, Math.floor(period));
    const frac = period - n;
    const sustain = kind === "Gitarre" ? 3.2 : kind === "E-Bass" ? 5 : 3.8;
    const t60 = sustain * Math.pow(261.6 / hz, kind === "Gitarre" ? .45 : .2);
    const loss = Math.pow(10, -3 / (t60 * hz));
    const bright = clamp((kind === "E-Bass" ? .35 : kind === "Pick-Bass" ? .75 : .6) * Math.sqrt(tone), .08, .98);
    const line = new Float32Array(n + 2);
    let seed = (Math.round(hz * 1000) ^ 0x5bd1e995) & 0x7fffffff, low = 0;
    for (let i = 0; i < line.length; i++) {
      seed = (seed * 1103515245 + 12345) & 0x7fffffff;
      low += bright * ((seed / 0x3fffffff - 1) - low);
      line[i] = low;
    }
    let mean = 0;
    for (let i = 0; i < line.length; i++) mean += line[i];
    mean /= line.length;
    for (let i = 0; i < line.length; i++) line[i] -= mean;
    // Averaging filter with a tuned fractional delay keeps high notes in pitch.
    const damping = clamp(.5 - bright * .1, .38, .5);
    const ap = (1 - frac) / (1 + frac);
    let idx = 0, apIn = 0, apOut = 0, env = 1;
    const stopAt = Math.round(held * RATE), fade = Math.exp(-4 / Math.max(1, rel * RATE));
    for (let i = 0; i < length; i++) {
      const a = line[idx], b = line[(idx + 1) % line.length];
      let y = loss * ((1 - damping) * a + damping * b);
      const delayed = ap * (y - apOut) + apIn;
      apIn = y; apOut = delayed; y = delayed;
      line[idx] = y;
      idx = (idx + 1) % line.length;
      if (i > stopAt) env *= fade;
      data[i] = a * env;
    }
    const src = ctx.createBufferSource();
    src.buffer = buffer;
    const body = ctx.createBiquadFilter();
    body.type = kind === "Gitarre" ? "peaking" : "lowpass";
    body.frequency.value = kind === "Gitarre" ? 220 : kind === "E-Bass" ? 1400 : 2600;
    if (kind === "Gitarre") { body.gain.value = 4; body.Q.value = 1.1; } else { body.Q.value = .7; }
    const vca = ctx.createGain();
    vca.gain.value = (kind === "Gitarre" ? .4 : .55) * Math.pow(vel / 96, .8);
    src.connect(body).connect(vca).connect(kind === "Gitarre" ? pan(ctx, .1) : ctx.createGain()).connect(out);
    src.start(when);
    if (kind === "Pick-Bass") tick(ctx, out, when, 1500, 6000, .002, .1 * Math.sqrt(tone));
  }

  const VOICES = {
    "Pluck": pluck, "Fläche": pad, "Bass": bass, "808": sub808,
    "E-Piano": (c, o, h, w, e, v, t, r) => epiano(c, o, h, w, e, v, t, r, false),
    "Wurli": (c, o, h, w, e, v, t, r) => epiano(c, o, h, w, e, v, t, r, true),
    "Gitarre": (c, o, h, w, e, v, t, r) => string(c, o, h, w, e, v, t, r, "Gitarre"),
    "E-Bass": (c, o, h, w, e, v, t, r) => string(c, o, h, w, e, v, t, r, "E-Bass"),
    "Pick-Bass": (c, o, h, w, e, v, t, r) => string(c, o, h, w, e, v, t, r, "Pick-Bass"),
  };

  /** An AudioBuffer works in every context, so one copy per imported sound is enough. */
  function sampleBuffer(asset) {
    if (!sampleBuffers.has(asset.id)) {
      const buffer = new AudioBuffer({ numberOfChannels: asset.channels.length, length: asset.length, sampleRate: RATE });
      asset.channels.forEach((d, c) => buffer.copyToChannel(d, c));
      sampleBuffers.set(asset.id, buffer);
      if (sampleBuffers.size > 24) sampleBuffers.delete(sampleBuffers.keys().next().value);
    }
    return sampleBuffers.get(asset.id);
  }

  /** The imported sound at another pitch: faster or slower playback, cut at the key release. */
  function sampled(ctx, out, sample, pitch, when, end, vel, timbre, rel) {
    const asset = sample && lookup(sample.asset);
    if (!asset) return;
    const src = ctx.createBufferSource();
    src.buffer = sampleBuffer(asset);
    src.playbackRate.value = Math.pow(2, (pitch - sample.root - (sample.cents || 0) / 100) / 12);
    const shelf = ctx.createBiquadFilter();
    shelf.type = "highshelf";
    shelf.frequency.value = 1500;
    shelf.gain.value = (timbre[0] - 55) * .18;
    const vca = ctx.createGain();
    const level = vel / 96;
    vca.gain.setValueAtTime(0, when);
    vca.gain.linearRampToValueAtTime(level, when + .001);
    vca.gain.setValueAtTime(level, end);
    vca.gain.setTargetAtTime(0, end, rel / 4);
    src.connect(shelf).connect(vca).connect(out);
    src.start(when);
    src.stop(end + rel);
  }

  function voice(ctx, out, sound, pitch, when, seconds, vel, timbre, sample = null) {
    if (sound === M.CUSTOM) {
      sampled(ctx, out, sample, pitch, when, when + Math.max(.02, seconds), vel, timbre, release(sound, timbre));
      return;
    }
    const render = VOICES[sound] || VOICES["E-Piano"];
    render(ctx, out, hzOf(pitch), when, when + Math.max(.02, seconds), vel, timbre, release(sound, timbre));
  }

  /** Stereo reflections for "Raum". A short decaying noise impulse per channel. */
  function room(ctx) {
    if (!rooms.has(ctx)) {
      const length = Math.round(RATE * 1.3);
      const buffer = ctx.createBuffer(2, length, RATE);
      for (let c = 0; c < 2; c++) {
        const data = buffer.getChannelData(c);
        let seed = 777 + c * 991;
        for (let i = 0; i < length; i++) {
          seed = (seed * 1103515245 + 12345) & 0x7fffffff;
          const t = i / RATE;
          data[i] = (seed / 0x3fffffff - 1) * Math.exp(-t / .28) * (t < .008 ? t / .008 : 1);
        }
      }
      rooms.set(ctx, buffer);
    }
    return rooms.get(ctx);
  }

  function bus(ctx, destination, timbre) {
    const input = ctx.createGain();
    input.connect(destination);
    if (timbre[2] > 0) {
      const conv = ctx.createConvolver();
      conv.buffer = room(ctx);
      const wet = ctx.createGain();
      wet.gain.value = timbre[2] / 100 * .5;
      input.connect(conv).connect(wet).connect(destination);
    }
    return input;
  }

  function renderKey(track) {
    const s = track.instrument === M.CUSTOM && track.sample;
    return JSON.stringify([track.instrument, track.timbre, track.notes, s ? [s.asset, s.root, s.cents] : null]);
  }

  /** Render a note track into one buffer that starts at `at` on the timeline. */
  function render(track) {
    if (!track.notes.length) return Promise.resolve(null);
    const key = renderKey(track);
    if (renders.has(key)) return renders.get(key);
    const at = Math.min(...track.notes.map(n => n[0]));
    const last = Math.max(...track.notes.map(n => n[1]));
    const tail = release(track.instrument, track.timbre) * 2 + (track.timbre[2] > 0 ? 1.4 : .2);
    const length = Math.ceil(last - at + tail * RATE);
    const ctx = new OfflineAudioContext(2, length, RATE);
    const input = bus(ctx, ctx.destination, track.timbre);
    for (const [s, e, p, v] of track.notes) {
      voice(ctx, input, track.instrument, p, (s - at) / RATE, (e - s) / RATE, v, track.timbre, track.sample);
    }
    const job = ctx.startRendering().then(buffer => ({ buffer, at }));
    renders.set(key, job);
    if (renders.size > 40) renders.delete(renders.keys().next().value);
    return job;
  }

  function preview(ctx, destination, sound, pitch, vel, timbre, seconds = .45, sample = null) {
    const input = bus(ctx, destination, timbre);
    voice(ctx, input, sound, pitch, ctx.currentTime + .01, seconds, vel, timbre, sample);
  }

  /** The app tells the synth where imported sounds live: id => asset. */
  function useAssets(find) { lookup = find; }

  root.SW.synth = { render, preview, voice, release, useAssets };
})(window);
