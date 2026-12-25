"""From sound to notes.

  1. Demucs splits the song into singing, bass, drums and other instruments.
  2. SwiftF0 follows the pitch of the singing and of the bass.
     Basic Pitch finds all notes of the other instruments; the loudest and highest
     line among them is taken as the melody.
  3. Each result is a list of notes (start, end, MIDI number), one at a time.

It runs on this computer only, in the Python of song_tool/.venv (see install.py):
  listen.py song.mp3 notes.json
"""
import contextlib
import io
import json
import logging
import os
import subprocess
import sys
import tempfile
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault('HF_HOME', os.path.join(HERE, '.venv', 'models'))
if '--download' not in sys.argv:                # only the installation uses the internet
    os.environ['HF_HUB_OFFLINE'] = '1'

import numpy as np  # noqa: E402

warnings.filterwarnings('ignore')
SR = 44100
HOP = 0.016                                     # SwiftF0 gives one pitch every 16 ms
_models = {}


def read(path):
    """Sound file -> float array (2, samples) at 44.1 kHz."""
    import librosa
    import soundfile as sf
    try:
        y, sr = sf.read(str(path), dtype='float32', always_2d=True)
    except sf.LibsndfileError:                  # m4a and others: macOS can convert them
        if not os.path.exists('/usr/bin/afconvert'):
            raise ValueError('This file cannot be read. Use an MP3, WAV, FLAC or OGG file.')
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, 'x.wav')
            if subprocess.run(['/usr/bin/afconvert', '-f', 'WAVE', '-d', 'LEI16', str(path), f], capture_output=True).returncode:
                raise ValueError('This file cannot be read. Use an MP3, M4A, WAV, FLAC or OGG file.')
            y, sr = sf.read(f, dtype='float32', always_2d=True)
    y = y.T[:2]
    if len(y) == 1:
        y = np.repeat(y, 2, 0)
    if sr != SR:
        y = librosa.resample(y, orig_sr=sr, target_sr=SR)
    return y


def splitter():
    from demucs.pretrained import get_model
    if 'demucs' not in _models:
        _models['demucs'] = get_model('htdemucs').eval()
    return _models['demucs']


def split(y):
    """Song -> dict of mono parts: vocals, bass, drums, other."""
    import torch
    from demucs.apply import apply_model
    m = splitter()
    x = torch.from_numpy(np.ascontiguousarray(y))
    mean, std = x.mean(), x.mean(0).std() + 1e-8
    x = ((x - mean) / std)[None]
    device = 'mps' if torch.backends.mps.is_available() else 'cuda' if torch.cuda.is_available() else 'cpu'
    with torch.no_grad():
        try:
            out = apply_model(m, x, device=device, shifts=0, split=True, overlap=0.25)[0]
        except RuntimeError:                    # not enough graphics memory
            out = apply_model(m, x, device='cpu', shifts=0, split=True, overlap=0.25)[0]
    out = (out * std + mean).cpu().numpy()
    return {name: part.mean(0) for name, part in zip(m.sources, out)}


def pitch(x):
    """Pitch curve: MIDI numbers (float) and confidence, one value per 16 ms."""
    import librosa
    from swift_f0 import SwiftF0
    if 'f0' not in _models:
        _models['f0'] = SwiftF0()
    r = _models['f0'].detect(librosa.resample(x, orig_sr=SR, target_sr=16000), 16000)
    hz = np.maximum(np.asarray(r.pitch_hz, float), 1e-3)
    return 69 + 12 * np.log2(hz / 440), np.asarray(r.confidence, float)


def loudness(x, n):
    """Loudness in dB below the loud parts, one value per 16 ms."""
    size = int(SR * HOP)
    x = np.pad(x, (0, max(0, n * size - len(x))))[:n * size].reshape(n, size)
    e = np.sqrt((x ** 2).mean(1)) + 1e-7
    return 20 * np.log10(e / (np.percentile(e, 95) + 1e-7))


def tuning(m, ok):
    """How far the recording is from A = 440 Hz, in half steps (-0.5 to 0.5)."""
    if ok.sum() < 20:
        return 0.0
    a = np.angle(np.exp(2j * np.pi * m[ok]).mean()) / (2 * np.pi)
    return float(a)


def follow(m, conf, db, low, high, change=9.0, floor=-38.0):
    """Best path through 'silent' and all notes (Viterbi): small wobbles do not make new notes."""
    notes = np.arange(low, high + 1)
    ok = (conf > 0.5) & (db > floor)
    m = m - tuning(m, ok & (m > low) & (m < high))
    d = np.abs(m[:, None] - notes[None])
    on = np.minimum(d, 2.0) ** 2 * 1.6 * np.clip(conf, 0.2, 1)[:, None] + np.where(ok, 0.0, 1.6)[:, None]
    off = np.where(ok, 1.7, 0.0)[:, None]
    cost = np.hstack([off, on])
    n, k = cost.shape
    best, back = cost[0].copy(), np.zeros((n, k), np.int32)
    for t in range(1, n):
        j = int(best.argmin())
        jump = best[j] + change
        stay = best <= jump
        back[t] = np.where(stay, np.arange(k), j)
        best = np.where(stay, best, jump) + cost[t]
    path = np.empty(n, int)
    path[-1] = best.argmin()
    for t in range(n - 1, 0, -1):
        path[t - 1] = back[t, path[t]]
    return np.where(path > 0, path + low - 1, 0)


def attacks(x, n):
    """Strength of new attacks, one value per 16 ms, 1 = clear attack."""
    import librosa
    hop = int(SR * HOP)
    o = librosa.onset.onset_strength(y=x, sr=SR, hop_length=hop, n_mels=64, fmax=8000)
    o = np.pad(o, (0, max(0, n - len(o))))[:n]
    return o / (np.percentile(o, 97) + 1e-9)


def notes_from(path, att, db, shortest=0.09, again=0.55, dip=5.0):
    """Path -> notes. A new attack or a short dip in loudness repeats the same pitch."""
    out, n, i = [], len(path), 0
    gap = int(round(0.11 / HOP))
    while i < n:
        j = i
        while j < n and path[j] == path[i]:
            j += 1
        if path[i]:
            cuts, last = [i], i
            for t in range(i + gap, j - gap + 1):
                a = att[max(0, t - 2):t + 3]
                fall = db[max(i, t - 6):t + 1].max() - db[max(i, t - 4):t + 1].min()
                rise = db[t:min(j, t + 6)].max() - db[max(i, t - 4):t + 1].min()
                if t - last >= gap and att[t] == a.max() and att[t] > again and (min(fall, rise) > dip or att[t] > 2 * again):
                    cuts.append(t)
                    last = t
            for a, b in zip(cuts, cuts[1:] + [j]):
                if (b - a) * HOP >= shortest:
                    out.append((round(a * HOP, 3), round(b * HOP, 3), int(path[i])))
        i = j
    return out


def sung(x):
    """Singing. The note splitter of SwiftF0 keeps vibrato and slides inside one note."""
    from swift_f0 import SwiftF0, segment_notes
    import librosa
    if 'f0' not in _models:
        _models['f0'] = SwiftF0()
    r = _models['f0'].detect(librosa.resample(x, orig_sr=SR, target_sr=16000), 16000)
    m = np.array([(n.start, n.end, 69 + 12 * np.log2(n.pitch_hz / 440)) for n in segment_notes(r)]).reshape(-1, 3)
    if not len(m):
        return []
    m[:, 2] -= tuning(m[:, 2], np.ones(len(m), bool))
    db = loudness(x, len(r.timestamps))
    out = []
    for a, b, p in m:
        if b - a >= 0.06 and 38 <= p <= 90 and db[int(a / HOP):int(b / HOP) + 1].max() > -35:
            out.append((round(float(a), 3), round(float(b), 3), int(round(p))))
    return out


def bass(x):
    m, c = pitch(x)
    db = loudness(x, len(m))
    return notes_from(follow(m, c, db, 26, 62, change=14.0, floor=-30.0), attacks(x, len(m)), db, 0.1, 0.4, 3.0)


def played(x, low=50, high=93):
    """Melody played by instruments: the clearest high line among all notes."""
    import basic_pitch
    import soundfile as sf
    logging.getLogger().setLevel(logging.ERROR)
    from basic_pitch.inference import Model, predict
    if 'bp' not in _models:
        _models['bp'] = Model(os.path.join(os.path.dirname(basic_pitch.__file__), 'saved_models', 'icassp_2022', 'nmp.onnx'))
    with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
        f = os.path.join(d, 'x.wav')
        sf.write(f, x, SR)
        _, _, found = predict(f, _models['bp'], onset_threshold=0.5, frame_threshold=0.3, minimum_note_length=80)
    found = [(a, b, int(p), float(v)) for a, b, p, v, *_ in found if low <= p <= high]
    return line(found)


def line(found, rest=0.8, height=24.0, jump=0.03, change=0.4, dt=0.02):
    """One line out of overlapping notes (start, end, pitch, loudness).

    Best path (Viterbi): loud and high notes count more, jumps cost, weak notes lose against a rest.
    """
    if not found:
        return []
    n = int(max(f[1] for f in found) / dt) + 2
    low, high = min(f[2] for f in found), max(f[2] for f in found)
    k = high - low + 1
    weight, start = np.zeros((n, k)), np.zeros((n, k), bool)
    loud = np.percentile([f[3] for f in found], 75)
    for a, b, p, v in found:
        i, j = int(a / dt), max(int(a / dt) + 1, int(b / dt))
        weight[i:j, p - low] = np.maximum(weight[i:j, p - low], v / loud * (1 + (p - 60) / height))
        start[i, p - low] = True
    gain = np.hstack([np.zeros((n, 1)), np.where(weight > 0, weight - rest, -3.0)])       # column 0 = rest
    cost = np.full((k + 1, k + 1), change / 2)
    far = np.abs(np.arange(k)[:, None] - np.arange(k)[None])
    cost[1:, 1:] = change + jump * np.minimum(far, 24)
    np.fill_diagonal(cost, 0)
    cost *= 0.05 / dt
    best, back = gain[0].copy(), np.zeros((n, k + 1), np.int32)
    for t in range(1, n):
        c = best[:, None] - cost
        back[t] = c.argmax(0)
        best = c.max(0) + gain[t]
    path = np.empty(n, int)
    path[-1] = best.argmax()
    for t in range(n - 1, 0, -1):
        path[t - 1] = back[t, path[t]]
    out, i = [], 0
    while i < n:
        j = i + 1
        while j < n and path[j] == path[i] and not (path[i] and start[j, path[i] - 1]):
            j += 1
        if path[i] and (j - i) * dt >= 0.07:
            out.append((round(i * dt, 3), round(j * dt, 3), int(path[i] - 1 + low)))
        i = j
    return out


def listen(path, say=lambda step, text: None):
    """The whole job. Returns what the song library stores."""
    say(0, 'Reading the file')
    y = read(path)
    seconds = y.shape[1] / SR
    if seconds < 5:
        raise ValueError('This file is shorter than 5 seconds.')
    if np.abs(y).max() < 1e-3:
        raise ValueError('This file is silent.')
    say(1, 'Splitting singing, bass and instruments')
    part = split(y)
    say(2, 'Finding the notes of the singing')
    voice = sung(part['vocals'])
    say(3, 'Finding the melody of the instruments')
    lead = played(part['other'] + part['vocals'])
    say(4, 'Finding the bass')
    low = bass(part['bass'])
    rms = lambda x: float(np.sqrt((x ** 2).mean()))
    share = rms(part['vocals']) / (rms(sum(part.values())) + 1e-9)
    time = sum(b - a for a, b, _ in voice) / seconds
    level = np.abs(y).mean(0)                   # outline of the loudness for the page, 10 values per second
    size = SR // 10
    level = level[:len(level) // size * size].reshape(-1, size).max(1)
    return dict(seconds=round(seconds, 2), sung=bool(share > 0.15 and time > 0.15),
                melody=dict(sung=voice, played=lead), bass=low,
                level=[round(float(v), 2) for v in level / level.max()])


if __name__ == '__main__':
    if sys.argv[1:] == ['--download']:
        splitter()
        sys.exit()
    try:
        result = listen(sys.argv[1], lambda step, text: print(f'@{step} {text}', flush=True))
        with open(sys.argv[2], 'w') as f:
            json.dump(result, f)
    except Exception as e:
        print('@error', ' '.join(str(e).split()) or type(e).__name__, flush=True)
        sys.exit(1)
