"""Finds the beats of a recording and the note files that belong to it.

  match.py song.mp3 heard.json out.json "Name of the song" [own.mid ...]

A note file counts only if its harmonies follow the recording from start to end. The comparison (dynamic time warping of
chroma, all 12 keys) also tells which moment of the file is which moment of the recording.
Runs in the Python of song_tool/.venv, without the internet.
"""
import json
import re
import sys
import warnings
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from song_tool import collect, listen, midi  # noqa: E402

warnings.filterwarnings('ignore')
RATE = 4                                        # comparisons per second


def norm(c):
    c = np.log1p(5 * c)
    return c / (np.linalg.norm(c, axis=0) + 1e-6)


def recording(path):
    """-> chroma, note starts per pitch class, beats (seconds), True if the beat is steady enough to snap to"""
    import librosa
    y = librosa.resample(listen.read(path).mean(0), orig_sr=listen.SR, target_sr=22050)
    hop = 1024
    c = librosa.feature.chroma_cqt(y=librosa.effects.harmonic(y, margin=2), sr=22050, hop_length=hop)
    cells = (np.arange(c.shape[1]) * hop / 22050 * RATE).astype(int)
    n = cells[-1] + 1
    chroma = np.stack([np.bincount(cells, row, n) / np.maximum(1, np.bincount(cells, minlength=n)) for row in c])
    hop = 512
    fine = np.log1p(20 * librosa.feature.chroma_stft(y=y, sr=22050, n_fft=2048, hop_length=hop, norm=None) ** 0.5)
    starts = np.maximum(0, np.diff(fine, axis=1, prepend=fine[:, :1]))
    starts /= starts.mean() + 1e-9
    onset = librosa.onset.onset_strength(y=y, sr=22050, hop_length=hop, aggregate=np.median)
    _, frames = librosa.beat.beat_track(onset_envelope=onset, sr=22050, hop_length=hop, trim=False)
    beats = librosa.frames_to_time(frames, sr=22050, hop_length=hop)
    return norm(chroma), starts, *steady(beats, len(y) / 22050)


def steady(beats, seconds):
    if len(beats) < 12:
        return [], False
    d = np.diff(beats)
    size = np.median(d)
    ok = float((np.abs(d / size - 1) < 0.08).mean())
    wide = np.array([np.median(beats[max(0, i - 2):i + 3] - size * np.arange(max(0, i - 2), min(len(beats), i + 3))) + size * i for i in range(len(beats))])
    before = np.arange(wide[0] - size, -size, -size)[::-1]
    after = np.arange(wide[-1] + size, seconds + 2 * size, size)
    wide = np.concatenate([before, wide, after])            # the whole song has beats, also a quiet start
    if size > 0.75:                                         # slow count: use the half beats too
        wide = np.sort(np.concatenate([wide, (wide[1:] + wide[:-1]) / 2]))
    return [round(float(b), 3) for b in wide], ok >= 0.85


def chroma_of(song):
    n = int(song['seconds'] * RATE) + 1
    c = np.zeros((12, n))
    for v in song['voices']:
        if v['drums']:
            continue
        for a, b, p, loud in v['notes']:
            b = min(b, a + 3)
            for i in range(int(a * RATE), min(n, int(b * RATE) + 1)):
                c[p % 12, i] += max(0, min(b, (i + 1) / RATE) - max(a, i / RATE)) * loud
    return norm(c / 127)


def compare(audio, notes):
    """-> cost (small = alike), distance to the next best key, key change, [(time in the file, time in the recording)]"""
    import librosa
    found = []
    for key in range(12):
        x = np.roll(notes, key, 0)
        swap = x.shape[1] > audio.shape[1]              # the shorter one is searched inside the longer one
        q, r = (audio, x) if swap else (x, audio)
        cost = 1 - q.T @ r
        ways = []
        for part in (True, False):                      # a part of the recording, or all of it from start to end
            if not part and r.shape[1] > 1.35 * q.shape[1]:
                continue
            try:
                total, way = librosa.sequence.dtw(C=cost, subseq=part, step_sizes_sigma=np.array([[1, 1], [1, 2], [2, 1]]),
                                                  weights_mul=np.array([1.0, 1.1, 2.1]))
            except Exception:
                continue
            ways.append((float(total[-1].min() if part else total[-1, -1]) / len(q.T) - (0 if part else 0.05), way[::-1]))
        if ways:
            value, way = min(ways, key=lambda w: w[0])
            found.append((value, key, [(int(j), int(i)) if swap else (int(i), int(j)) for i, j in way]))
    if len(found) < 2:
        return None
    found.sort(key=lambda f: f[0])
    best, key, way = found[0]
    pairs = [(a / RATE, b / RATE) for a, b in way[::RATE * 2]] + [(way[-1][0] / RATE, way[-1][1] / RATE)]
    return best, found[1][0] - best, key, pairs


def sharpen(starts, song, shift, pairs, rate):
    """The comparison is only exact to a quarter of a second. Around each pair, move the notes of the file until their
    starts fall on the starts in the sound. rate = length in the recording / length in the file, None if it changes."""
    there, here = np.array(pairs).T
    fps, lags = 22050 / 512, np.arange(-26, 27)
    notes = np.array(sorted((a, (p + shift) % 12) for v in song['voices'] if not v['drums'] for a, _, p, _ in v['notes']))
    favour = np.exp(-0.5 * (lags / fps / 0.3) ** 2)
    found = []
    for t, h in zip(there, here):
        a, b = max(there[0], t - 10), min(there[-1], t + 10)
        slope = rate or (np.interp(b, there, here) - np.interp(a, there, here)) / max(0.1, b - a)
        near = notes[(np.abs(notes[:, 0] - t) < 6) & (notes[:, 0] >= there[0]) & (notes[:, 0] <= there[-1])]
        frames = ((h + (near[:, 0] - t) * slope) * fps).round().astype(int)[:, None] + lags
        value = (starts[near[:, 1].astype(int)[:, None], np.clip(frames, 0, starts.shape[1] - 1)] * ((frames >= 0) & (frames < starts.shape[1]))).sum(0) * favour
        found.append(h + lags[int(value.argmax())] / fps if value.any() else h)
    if rate:                                            # single wrong places: follow the neighbours
        off = np.array(found) - rate * there
        found = rate * there + [np.median(off[max(0, i - 2):i + 3]) for i in range(len(off))]
    return list(zip(there.tolist(), np.maximum.accumulate(np.maximum(0, found)).tolist()))


def pace(beats, own, pairs):
    """Length in the recording / length in the file, if it is the same everywhere (pop music), else None."""
    there, here = np.array(pairs).T
    span = min(20, (there[-1] - there[0]) / 2)
    t = np.arange(there[0], there[-1] - span + 0.1, 4)
    slopes = (np.interp(t + span, there, here) - np.interp(t, there, here)) / span
    middle = float(np.median(slopes))
    if len(beats) > 12 and len(own) > 12 and middle > 0:
        (a, even), (b, own_even) = ((np.median(d), (np.abs(d / np.median(d) - 1) < 0.05).mean()) for d in (np.diff(beats), np.diff(own)))
        if even >= 0.9 and own_even >= 0.85:            # the beats know it best, but may count half or double
            return min((float(a / b) * k for k in (1 / 4, 1 / 3, 1 / 2, 2 / 3, 1, 3 / 2, 2, 3, 4)), key=lambda r: abs(np.log(r / middle)))
    return middle if (np.abs(slopes / max(middle, 0.1) - 1) < 0.04).mean() >= 0.6 else None


def main(path, heard_path, out, name, *own):
    print('@5 Finding the beat', flush=True)
    heard = json.loads(Path(heard_path).read_text())
    audio, starts, beats, even = recording(path)
    print('@6 Looking for a note file of this song', flush=True)
    wanted = [dict(title=Path(f).name, artist='', source='own', data=Path(f).read_bytes()) for f in own]
    for i, artist, title, source in collect.search(name):
        wanted.append(dict(id=i, title=title, artist=artist, source=source, data=collect.midi(i)))
    known = heard['melody']['sung' if heard['sung'] else 'played']
    files, seen = [], set()
    for f in wanted:
        data = f.pop('data')
        try:
            song = midi.read(data)
            if not 8 <= song['seconds'] <= 1500 or all(v['drums'] or not v['notes'] for v in song['voices']) or (key := hash(str(song['voices']))) in seen:
                continue
            seen.add(key)
            result = compare(audio, chroma_of(song))
            if not result:
                continue
            cost, margin, shift, pairs = result
            rate = pace(beats, song['beats'], pairs)
            for _ in range(2):                          # the finer map also gives a better rate
                pairs = sharpen(starts, song, shift, pairs, rate)
                rate = pace(beats, song['beats'], pairs)
            there, here = zip(*pairs)
            back = [(float(np.interp(a, here, there)), float(np.interp(b, here, there)), p - shift) for a, b, p in known if here[0] <= a <= here[-1]]
            f.update(midi.tune(song, back))
        except Exception as e:                          # a strange file must not stop the search
            print(f['title'], repr(e), file=sys.stderr)
            continue
        part = min(1.0, song['seconds'] / heard['seconds'])
        f.update(beats=song['beats'], seconds=song['seconds'], map=[[round(a, 3), round(b, 3)] for a, b in pairs],
                 pace=rate, cost=round(cost, 3), margin=round(margin, 3), shift=shift,
                 ok=bool(f['source'] == 'own' or part >= 0.25 and (shift == 0 and margin >= 0.03 and cost < 0.45 or margin >= 0.1)))
        f['rank'] = round(cost - margin + 0.15 * (1 - part) - 0.8 * f['agree'] - (f['source'] == 'own'), 3)
        files.append(f)
    files.sort(key=lambda f: (not f['ok'], f['rank']))
    Path(out).write_text(json.dumps(dict(beats=beats, steady=even, searched=collect.NOTES.exists(), files=[f for f in files if f['ok']][:5])))


if __name__ == '__main__':
    try:
        main(*sys.argv[1:])
    except Exception as e:
        print('@error', ' '.join(str(e).split()) or type(e).__name__, flush=True)
        sys.exit(1)
