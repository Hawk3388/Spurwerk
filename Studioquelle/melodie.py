"""Zeitbezogenes Vocal-Tuning nach dem YIN-/TD-PSOLA-Verfahren aus Gods plan/profi_mix.py."""
from functools import lru_cache

import numpy as np
from scipy import signal
from scipy.ndimage import gaussian_filter1d, median_filter

RATE = 44100
HOP = 441
HARMONY_HOP = 8 * HOP


def mono(samples):
    if samples.shape[1] == 1:
        return samples[:, 0]
    # Use one real channel for pitch marks, including out-of-phase stereo recordings.
    return samples[:, np.argmax(np.einsum("ij,ij->j", samples, samples))]


def runs(mask):
    change = np.diff(np.r_[False, mask, False].astype(np.int8))
    return zip(np.flatnonzero(change == 1), np.flatnonzero(change == -1))


@lru_cache(maxsize=6)
def pitches(asset, start, stop):
    """YIN difference function in bounded batches, one pitch estimate per 10 ms."""
    x = mono(asset.samples[start:stop])
    down = signal.resample_poly(x, 160, 441)
    width, minlag, maxlag = 560, 17, 246
    span = width + maxlag + 1
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(down,(span//2, span)), span)[::160]
    frames = frames[:(len(x)+HOP-1)//HOP]
    hz, error, rms = np.zeros((3, len(frames)))
    lags = np.arange(maxlag+1)
    for begin in range(0, len(frames), 256):
        block = frames[begin:begin+256].astype(np.float64)
        corr = np.fft.irfft(np.fft.rfft(block,2048) * np.fft.rfft(block[:,:width],2048).conj(),2048)[:,:maxlag+1]
        power = np.pad(np.cumsum(block**2,axis=1), ((0,0),(1,0)))
        e = power[:,lags+width]-power[:,lags]
        diff = np.maximum(0,e[:,:1]+e-2*corr)[:,1:]
        normalized = diff*lags[1:]/np.maximum(np.cumsum(diff,axis=1),1e-12)
        search = normalized[:,minlag-1:]
        minima = (search[:,1:-1] <= search[:,:-2]) & (search[:,1:-1] < search[:,2:]) & (search[:,1:-1] < .15)
        idx = np.where(minima.any(axis=1), 1+minima.argmax(axis=1), np.argmin(search,axis=1))
        idx = np.clip(idx,1,search.shape[1]-2)
        row = np.arange(len(block))
        a,b,c = search[row,idx-1],search[row,idx],search[row,idx+1]
        shift = np.clip(.5*(a-c)/np.maximum(a-2*b+c,1e-9),-.5,.5)
        dest = slice(begin,begin+len(block))
        hz[dest] = 16000/(minlag+idx+shift)
        error[dest] = b
        rms[dest] = np.sqrt(power[:,width]/width)
    voiced = (error < .20) & (rms > max(.00015,np.percentile(rms,95)*.01)) & (hz>65) & (hz<900)
    for a,b in runs(voiced):
        if b-a < 5:
            voiced[a:b] = False
        else:
            hz[a:b] = median_filter(hz[a:b],size=5,mode="nearest")
    return hz, error, voiced


@lru_cache(maxsize=6)
def harmonic_frames(asset, start, stop):
    """Local pitch-class evidence from spectral peaks, with rejection of broadband percussion."""
    samples = asset.samples[start:stop]
    size = 8192
    padded = np.pad(samples, ((size//2,size//2),(0,0)))
    window = np.hanning(size)[:,None]
    hist = np.zeros(((len(samples)+HARMONY_HOP-1)//HARMONY_HOP,12),np.float32)
    for i, row in enumerate(hist):
        pos = i*HARMONY_HOP
        spec = np.abs(np.fft.rfft(padded[pos:pos+size]*window,axis=0)).mean(axis=1)
        band = spec[14:300]  # 75 Hz to 1.6 kHz
        peak = band.max()
        if peak < .12 or peak < 6*max(1e-7,band.mean()):
            continue
        idx,_ = signal.find_peaks(band,height=peak*.12,prominence=peak*.065)
        if not len(idx):
            continue
        idx = idx[np.argsort(band[idx])[-8:]]+14
        a,b,c = np.log(np.maximum(1e-9,spec[np.stack((idx-1,idx,idx+1))]))
        shift = np.clip(.5*(a-c)/np.minimum(a-2*b+c,-1e-9),-.5,.5)
        midi = 69+12*np.log2((idx+shift)*RATE/(size*440))
        weights = (spec[idx]/peak)**1.25
        np.add.at(row,np.rint(midi).astype(int)%12,weights)
        row /= max(1.,row.max())
    # Dismiss isolated frames (drum hits) rather than sustaining notes through silence.
    return median_filter(hist,size=(3,1),mode="nearest")


def context(tracks, voice, mode):
    if mode != "music":
        return ()
    return tuple((t.asset,t.start,t.stop,t.offset,t.role,t.gain if t.role!="Melodievorlage" else 0)
                 for t in tracks if t.role in ("Beat","Keyboard","Melodievorlage") and not t.mute
                 and t.offset < voice.offset+voice.length and t.offset+t.length > voice.offset)


def scale_notes(key):
    if key == 0:
        return np.ones(12,dtype=bool)
    degrees = (0,2,4,5,7,9,11) if key<=12 else (0,2,3,5,7,8,10)
    return np.isin((np.arange(12)-(key-1)%12)%12,degrees)


def correction_plan(voice, key, sources):
    hz, _, voiced = pitches(voice.asset,voice.start,voice.stop)
    times = voice.offset + np.arange(len(hz))*HOP
    harmony = np.zeros((len(times),12),dtype=np.float32)
    guide = np.full(len(times),np.nan)
    confidence = np.full(len(times),np.inf)
    for asset, start, stop, offset, role, gain in sources:
        rel = times-offset
        inside = (rel>=0)&(rel<stop-start)
        index = np.flatnonzero(inside)
        if not len(index):
            continue
        if role=="Melodievorlage":
            ref, err, valid = pitches(asset,start,stop)
            j = np.minimum((rel[index]+HOP//2)//HOP,len(ref)-1)
            use = valid[j] & (err[j]<.12) & (err[j]<confidence[index])
            guide[index[use]] = 69+12*np.log2(ref[j[use]]/440)
            confidence[index[use]] = err[j[use]]
        else:
            hist = harmonic_frames(asset,start,stop)
            j = np.minimum((rel[index]+HARMONY_HOP//2)//HARMONY_HOP,len(hist)-1)
            harmony[index] += hist[j] * 10**(gain/20)
    midi = 69+12*np.log2(np.maximum(1,hz)/440)
    candidates = np.rint(midi[:,None]).astype(int) + np.arange(-6,7)
    dist = np.abs(candidates-midi[:,None])
    allowed = scale_notes(key)[candidates%12]
    nearest = np.argmin(np.where(allowed,dist,np.inf),axis=1)
    notes = candidates[np.arange(len(hz)),nearest].astype(float)
    salience = np.take_along_axis(harmony,candidates%12,axis=1)
    peak = harmony.max(axis=1,keepdims=True)
    evidence = (peak>.01) & (salience>=.45*peak) & (dist<=3.0)
    if voice.key>=0:
        evidence &= allowed
    local = evidence.any(axis=1) & voiced
    score = np.where(evidence,dist-.35*salience/np.maximum(peak,1e-6),np.inf)
    notes[local] = candidates[local,np.argmin(score[local],axis=1)]
    # Same octave-nearest rule and five-semitone guard as the original vocal workflow.
    target = np.rint(guide) + 12*np.rint((midi-np.rint(guide))/12)
    guided = voiced & np.isfinite(target) & (np.abs(target-midi)<=5)
    if voice.key>=0:
        guided &= scale_notes(key)[np.nan_to_num(target).astype(int)%12]
    notes[guided] = target[guided]
    delta = np.zeros(len(hz))
    for a,b in runs(voiced):
        centers = median_filter(notes[a:b],size=5,mode="nearest")
        cents = (centers-midi[a:b]) * voice.strength/100
        delta[a:b] = gaussian_filter1d(cents, max(.55,3.8-.032*voice.strength),mode="nearest")
    counts = (int((local & ~guided).sum()),int(guided.sum()),int(voiced.sum()))
    return hz, voiced, 2**(delta/12), counts


def apply_contour(samples, hz, voiced, ratio):
    """Pitch-synchronous overlap-add, shared marks preserve stereo timing and clip length."""
    out = samples.copy()
    if len(samples) < RATE//25:
        return out
    margin = RATE//60+4
    x = np.pad(samples,((margin,margin),(0,0)))
    analysis = np.pad(signal.sosfiltfilt(signal.butter(2,900,fs=RATE,output="sos"),mono(samples)),margin)
    windows = {}
    for a,b in runs(voiced):
        start,end = max(0,a*HOP-HOP//2),min(len(samples),b*HOP-HOP//2)
        size = end-start
        if size<RATE*.04 or np.max(np.abs(np.log2(ratio[a:b])))<.001:
            continue
        frames = np.arange(a,b)*HOP-start
        grid = np.arange(size)
        periods = RATE/np.interp(grid,frames,hz[a:b])
        ratios = np.interp(grid,frames,ratio[a:b])
        mark = int(np.argmax(analysis[margin+start:margin+start+int(periods[0])]))
        marks = []
        while mark<size:
            marks.append(mark)
            period = periods[mark]
            lo,hi = mark+int(.7*period),mark+int(1.3*period)+1
            if hi>=size:
                break
            mark = lo+int(np.argmax(analysis[margin+start+lo:margin+start+hi]))
        if len(marks)<3:
            continue
        marks=np.asarray(marks)
        acc=np.zeros((size+2*margin,samples.shape[1]),np.float32)
        weight=np.zeros(len(acc),np.float32)
        dest=float(marks[0])
        while dest<size:
            k=min(np.searchsorted(marks,dest),len(marks)-1)
            if k and abs(marks[k-1]-dest)<abs(marks[k]-dest):
                k-=1
            mark=marks[k]
            p=int(periods[mark])
            if p not in windows:
                windows[p]=np.hanning(2*p+1).astype(np.float32)
            w=windows[p]
            lo=margin+int(round(dest))-p
            orig=margin+start+mark-p
            acc[lo:lo+len(w)] += x[orig:orig+len(w)]*w[:,None]
            weight[lo:lo+len(w)] += w
            d=min(int(dest),size-1)
            dest += periods[d]/ratios[d]
        w=weight[margin:margin+size]
        processed=acc[margin:margin+size]/np.maximum(w[:,None],1e-8)
        wet=np.clip((w-.25)*4,0,1)
        fade=min(round(.008*RATE),size//2)
        wet[:fade]*=np.linspace(0,1,fade)
        wet[-fade:]*=np.linspace(1,0,fade)
        out[start:end] += (processed-samples[start:end])*wet[:,None]
    return out


def clear_cache():
    pitches.cache_clear()
    harmonic_frames.cache_clear()

