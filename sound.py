"""Resonate's sound engine: drums, synth, effects and WAV output. No GUI imports."""
from pathlib import Path
import time
import wave

import numpy as np

RATE = 44100
STEPS = 16
DRUMS = ['Kick', 'Snare', 'Clap', 'Closed hat', 'Open hat', 'Tom']
WAVES = ['Saw', 'Square', 'Triangle', 'Sine']
NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
LOW, HIGH = 48, 72   # MIDI C3 to C5


# name: (tempo, {drum: 16 steps})
PRESETS = {
    'Hip hop': (90, {'Kick': 'x......x..x.....', 'Snare': '....x.......x...', 'Closed hat': 'x.x.x.x.x.x.x.x.'}),
    'Trap': (140, {'Kick': 'x.....x...x.....', 'Clap': '........x.......', 'Closed hat': 'x.x.x.xxx.x.xxxx'}),
    'Dancehall': (100, {'Kick': 'x..x....x..x....', 'Snare': '......x.......x.', 'Closed hat': 'x.x.x.x.x.x.x.x.'}),
    'Reggae one drop': (75, {'Kick': '........x.......', 'Snare': '........x.......', 'Closed hat': 'x.x.x.x.x.x.x.x.',
                             'Open hat': '..............x.'}),
    'House': (124, {'Kick': 'x...x...x...x...', 'Clap': '....x.......x...', 'Open hat': '..x...x...x...x.'}),
    'Rock': (115, {'Kick': 'x.......x.x.....', 'Snare': '....x.......x...', 'Closed hat': 'x.x.x.x.x.x.x.x.',
                   'Tom': '..............xx'}),
}


def new_pattern():
    return {'bpm': 100, 'bars': 2, 'drums': {name: [0]*STEPS for name in DRUMS}, 'notes': [],
            'wave': 'Saw', 'reverb': 0.0, 'echo': 0.0, 'filter': 0.0}


def validate(p):
    ok = (isinstance(p, dict) and isinstance(p.get('bpm'), int) and 40 <= p['bpm'] <= 240
          and p.get('bars') in (1, 2, 4, 8) and p.get('wave') in WAVES
          and all(isinstance(p.get(k), (int, float)) and 0 <= p[k] <= 1 for k in ('reverb', 'echo', 'filter'))
          and isinstance(p.get('drums'), dict) and set(p['drums']) == set(DRUMS)
          and all(isinstance(r, list) and len(r) == STEPS for r in p['drums'].values())
          and isinstance(p.get('notes'), list)
          and all(isinstance(n, list) and len(n) == 3 and all(isinstance(v, int) for v in n)
                  and 0 <= n[0] < STEPS and LOW <= n[1] <= HIGH and 1 <= n[2] <= STEPS-n[0] for n in p['notes']))
    if not ok:
        raise ValueError('Invalid beat pattern')
    return p


def drum(name):
    rng = np.random.default_rng(DRUMS.index(name))
    def t(seconds):
        return np.arange(int(RATE*seconds))/RATE
    def noise(x, sharp=False):
        n = rng.uniform(-1, 1, len(x))
        return np.diff(n, prepend=0)/2 if sharp else n
    if name in ('Kick', 'Tom'):
        x = t(.45 if name == 'Kick' else .35)
        base, sweep = (48, 110) if name == 'Kick' else (110, 90)
        phase = 2*np.pi*(base*x + sweep*(1-np.exp(-x*28))/28)
        return .9*np.sin(phase)*np.exp(-x*(8 if name == 'Kick' else 10))
    if name == 'Snare':
        x = t(.25)
        return .5*noise(x)*np.exp(-x*18) + .35*np.sin(2*np.pi*185*x)*np.exp(-x*25)
    if name == 'Clap':
        x = t(.25)
        env = sum(np.where(x >= d, np.exp(-(x-d)*60), 0) for d in (0, .012, .024)) + .6*np.exp(-x*16)
        return .35*noise(x, True)*env
    x = t(.07 if name == 'Closed hat' else .35)
    return .45*noise(x, True)*np.exp(-x*(70 if name == 'Closed hat' else 11))


def tone(midi, seconds, shape):
    x = np.arange(int(RATE*(seconds+.08)))/RATE
    freq = 440*2**((midi-69)/12)
    if shape == 'Sine':
        y = np.sin(2*np.pi*freq*x)
    else:
        # Additive synthesis keeps the upper notes free of harsh aliasing.
        y = np.zeros_like(x)
        for k in range(1, min(30, int((RATE/2)//freq))+1):
            if shape == 'Saw':
                y += np.sin(2*np.pi*k*freq*x)/k*.63
            elif k % 2:
                sign = 1 if shape == 'Square' or k % 4 == 1 else -1
                y += sign*np.sin(2*np.pi*k*freq*x)/(k if shape == 'Square' else k*k*.8)
    env = np.minimum(1, x/.008)*np.clip((seconds+.08-x)/.08, 0, 1)
    return .22*y*env


def step_seconds(pattern):
    return 60/pattern['bpm']/4


def render(pattern, bars=None):
    """One seamless stereo loop: tails that run past the end wrap to the start."""
    bars = bars or pattern['bars']
    step = step_seconds(pattern)
    length = int(round(step*STEPS*bars*RATE))
    out = np.zeros(length)
    def place(sound, at):
        start = int(round(at*RATE))
        np.add.at(out, (start+np.arange(len(sound))) % length, sound)
    kit = {name: drum(name) for name in DRUMS if any(pattern['drums'][name])}
    for bar in range(bars):
        origin = bar*STEPS*step
        for name, sound in kit.items():
            for i, on in enumerate(pattern['drums'][name]):
                if on:
                    place(sound, origin+i*step)
        for start, midi, size in pattern['notes']:
            place(tone(midi, size*step, pattern['wave']), origin+start*step)
    if pattern['filter']:
        cutoff = 16000*(1-pattern['filter'])**2+300
        freqs = np.fft.rfftfreq(length, 1/RATE)
        out = np.fft.irfft(np.fft.rfft(out)/np.sqrt(1+(freqs/cutoff)**8), length)
    if pattern['echo']:
        dry = out.copy()
        for n in range(1, 5):
            out += np.roll(dry, int(round(3*step*n*RATE)))*(pattern['echo']*.6)**n
    stereo = np.stack([out, out], axis=1)
    if pattern['reverb']:
        x = np.arange(min(length, int(RATE*1.6)))/RATE
        for side in (0, 1):
            tail = np.random.default_rng(10+side).normal(0, 1, len(x))*np.exp(-x*4)
            tail /= np.sqrt((tail**2).sum())
            wet = np.fft.irfft(np.fft.rfft(out)*np.fft.rfft(tail, length), length)
            stereo[:, side] += wet*pattern['reverb']*.6
    peak = np.abs(stereo).max(initial=0)
    if peak > .95:
        stereo *= .95/peak
    return stereo


def click_track(bpm, seconds=600):
    beat = int(round(60/bpm*RATE))
    x = np.arange(int(RATE*.03))/RATE
    bar = np.zeros(beat*4)
    for i in range(4):
        bar[i*beat:i*beat+len(x)] = .35*np.sin(2*np.pi*(1500 if i == 0 else 1000)*x)*np.exp(-x*90)
    return np.tile(bar, max(1, int(seconds*RATE/len(bar))))


def write_wav(path, samples):
    data = (np.clip(samples, -1, 1)*32767).astype('<i2')
    with wave.open(str(path), 'wb') as stream:
        stream.setnchannels(1 if data.ndim == 1 else data.shape[1])
        stream.setsampwidth(2)
        stream.setframerate(RATE)
        stream.writeframes(data.tobytes())


def library(folder):
    """A new, never-overwritten file path under Music/Resonate."""
    root = Path.home()/'Music'/'Resonate'/folder
    root.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    path, n = root/f'{folder[:-1]}-{stamp}.wav', 2
    while path.exists():
        path, n = root/f'{folder[:-1]}-{stamp}-{n}.wav', n+1
    return str(path)
