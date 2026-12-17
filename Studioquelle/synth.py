"""Band-limited subtractive synthesizer for Pluck, Fläche, Bass and 808.

Every filter position has its own wavetable, built from the exact harmonics of
the played key. The filter moves by fading between neighbouring tables, so it
cannot alias, click or become unstable.
"""
import numpy as np
from scipy import signal

from pegel import RATE

BLOCK = 2**16
STEPS = 48
SOUNDS = ("Bass","808","Pluck","Fläche")


def frequency(pitch):
    return 440*2**((pitch-69)/12)


def tables(hz, cutoffs, shape, resonance, poles):
    """One waveform per cutoff, with no harmonic above 19 kHz."""
    k = np.arange(1,max(1,int(19000/hz))+1)
    size = max(2048,2**int(np.ceil(np.log2(8*len(k)))))
    x = k*hz/cutoffs[:,None]
    gain = 1/np.sqrt((1-x*x)**2+(x/resonance)**2)
    if poles == 4:
        gain /= np.sqrt((1-x*x)**2+(x/.54)**2)
    spectrum = np.zeros((len(cutoffs),size//2+1),complex)
    spectrum[:,1:len(k)+1] = -.5j*size*shape(k)*gain
    waves = np.fft.irfft(spectrum,size,axis=1).astype(np.float32)
    return np.concatenate((waves,waves[:,:1]),axis=1)


def oscillators(hz, cutoff, shape, voices, resonance=.9, poles=4):
    """Sum detuned voices into stereo. Each voice is (cents, phase, pan, gain)."""
    low, high = float(cutoff.min()), float(cutoff.max())*1.001
    waves = tables(hz,np.geomspace(low,high,STEPS),shape,resonance,poles)
    size = waves.shape[1]-1
    waves = waves.ravel()
    out = np.zeros((len(cutoff),2),np.float32)
    for start in range(0,len(cutoff),BLOCK):
        part = cutoff[start:start+BLOCK]
        row = np.log(part/low)*((STEPS-1)/np.log(high/low))
        lower = np.minimum(row.astype(np.int64),STEPS-2)
        fade = (row-lower).astype(np.float32)
        lower *= size+1
        time = np.arange(start,start+len(part))
        for cents, phase, pan, gain in voices:
            at = (phase+time*(hz*2**(cents/1200)/RATE))%1*size
            index = at.astype(np.int64)
            between = (at-index).astype(np.float32)
            index += lower
            near = waves[index]*(1-between)+waves[index+1]*between
            index += size+1
            far = waves[index]*(1-between)+waves[index+1]*between
            voice = (near+(far-near)*fade)*gain
            # Constant power panning keeps the width even when summed to mono.
            angle = (pan+1)*np.pi/4
            out[start:start+len(part),0] += voice*np.cos(angle)
            out[start:start+len(part),1] += voice*np.sin(angle)
    return out


def saw(k):
    return 1/k


def hollow(k):
    """Saw with a weaker second harmonic, for a round bass."""
    return np.where(k%2==1,1.,.62)/k


def opened(brightness, velocity):
    """Both controls move the filter in octaves, as on a hardware synthesizer."""
    return 2**((brightness-55)/20+(velocity-96)/42)


def noise(seed, frames, band, decay):
    """A short transient. It gives the attack definition on small speakers."""
    frames = min(frames,round(decay*9*RATE))
    raw = np.random.default_rng(seed).standard_normal(frames)
    raw = signal.sosfilt(signal.butter(2,band,"bandpass",fs=RATE,output="sos"),raw)
    return raw*np.exp(-np.arange(frames)/(decay*RATE))


def pluck(hz, t, brightness, velocity):
    # Fast filter decay, slower level decay: bright attack, warm tail.
    tone = opened(brightness,velocity)
    key = (hz/261.6)**.45
    snap = np.exp(-t/.085)
    cutoff = np.clip(key*tone*(950+9500*snap+1900*np.exp(-t/.36)),hz*1.1,18000)
    voices = ((0,0,0,1.), (-7,.31,-.85,.8), (7.6,.67,.85,.8),
              (-12.5,.12,1,.5), (12.1,.83,-1,.5))
    body = oscillators(hz,cutoff,saw,voices,1.5)*.5
    level = .62*np.exp(-t/.17)+.38*np.exp(-t/(.62*(261.6/hz)**.2))
    root = .26*np.sin(2*np.pi*hz*t)*np.exp(-t/.34)
    body = body*level[:,None]+root[:,None]
    tick = noise(11,len(t),(1800,9000),.0022)*.34*min(1.6,tone)
    body[:len(tick)] += tick[:,None]
    return .335*(261.6/hz)**.12*body, .0008


def pad(hz, t, brightness, velocity):
    tone = opened(brightness,velocity)
    key = (hz/261.6)**.5
    motion = 1+.13*np.sin(2*np.pi*.19*t-1.2)
    cutoff = np.clip(key*tone*motion*(3000-1500*np.exp(-t/.5)),hz*1.1,18000)
    voices = ((0,0,0,.9), (-4.5,.37,-.6,.65), (4.9,.71,.6,.65), (-9.4,.13,.9,.6),
              (9.1,.59,-.9,.6), (-14.2,.88,-1,.4), (14.6,.24,1,.4))
    body = oscillators(hz,cutoff,saw,voices,.75,2)*.5
    body += .22*np.sin(2*np.pi*hz*t)[:,None]
    return .16*body, .13


def bass(hz, t, brightness, velocity):
    tone = opened(brightness,velocity)
    cutoff = np.clip(tone*(430+5*hz)*(1+3.2*np.exp(-t/.095)),hz*1.2,16000)
    # One centred oscillator keeps the low end solid in mono and on every key.
    body = oscillators(hz,cutoff,hollow,((0,0,0,1.),),1.35)[:,0]*np.sqrt(2)
    body = .62*body+.6*np.sin(2*np.pi*hz*t)
    body *= .8+.2*np.exp(-t/.12)
    drive = 1.15
    return .235*np.tanh(drive*body)/np.tanh(drive), .006


def sub808(hz, t, brightness, velocity):
    # The pitch drops about an octave and a half into the played key.
    phase = 2*np.pi*hz*t
    phase += 2*np.pi*min(95,hz*1.8)*.021*(-np.expm1(-t/.021))
    level = .88*np.exp(-t/.72)+.12*np.exp(-t/.06)
    # Saturation adds the overtones that make an 808 audible on a phone.
    drive = (.9+.048*brightness)*(velocity/96)**.8*min(1,(330/hz)**.5)
    body = level*(np.sin(phase)+.17*level*np.sin(2*phase))
    body = np.tanh(drive*body)/np.tanh(drive)*np.exp(-t/2.2)
    knock = noise(29,len(t),(500,4200),.0035)*.22*opened(brightness,velocity)**.5
    body[:len(knock)] += knock
    return .25*body, .0015


def voice(sound, pitch, frames, velocity, brightness):
    """Return the raw voice and its attack in seconds. Pluck and pad are stereo."""
    t = np.arange(frames)/RATE
    render = {"Bass":bass,"808":sub808,"Pluck":pluck,"Fläche":pad}[sound]
    body, attack = render(frequency(pitch),t,brightness,velocity)
    return body.reshape(frames,-1), attack
