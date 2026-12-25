"""Reads MIDI files: notes in seconds, one list per instrument, and the times of the beats. Standard library only."""
import struct
from bisect import bisect_right


class MidiError(Exception):
    pass


def _number(d, i):
    """Number of variable length -> (value, next place)."""
    v = 0
    for _ in range(4):
        b = d[i]
        i += 1
        v = v << 7 | b & 127
        if b < 128:
            break
    return v, i


def _track(d, i, end, n, notes, tempos, names, programs):
    t, status, held, program = 0, 0, {}, {}
    while i < end:
        step, i = _number(d, i)
        t += step
        if d[i] & 128:
            status = d[i]
            i += 1
        kind, ch = status >> 4, status & 15
        if status == 255:
            what = d[i]
            size, i = _number(d, i + 1)
            if what == 0x51 and size == 3:
                tempos.append((t, int.from_bytes(d[i:i + 3], 'big')))
            elif what == 3 and n not in names:
                text = d[i:i + size]
                try:
                    text = text.decode('utf-8')
                except UnicodeDecodeError:
                    text = text.decode('latin-1')
                names[n] = ' '.join(''.join(c if c.isprintable() else ' ' for c in text).split())
            i += size
            if what == 0x2F:
                break
        elif status in (0xF0, 0xF7):
            size, i = _number(d, i)
            i += size
        elif kind in (8, 9):
            p, v = d[i], d[i + 1]
            i += 2
            if (ch, p) in held:
                start, loud = held.pop((ch, p))
                if t > start:
                    notes.setdefault((n, ch), []).append((start, t, p, loud))
            if kind == 9 and v:
                held[ch, p] = (t, v)
                programs.setdefault((n, ch), program.get(ch, 0))
        elif kind in (0xC, 0xD):
            if kind == 0xC:
                program[ch] = d[i]
            i += 1
        elif kind in (0xA, 0xB, 0xE):
            i += 2
        else:
            raise MidiError('damaged')
    return t


def read(d):
    """bytes -> dict(voices=[dict(name, program, drums, notes=[(start, end, pitch, loudness)])], beats=[...], seconds)"""
    if d[:4] == b'RIFF':
        d = d[d.find(b'MThd'):]
    if d[:4] != b'MThd':
        raise MidiError('This is not a MIDI file.')
    size, _, count, division = struct.unpack('>IHHH', d[4:14])
    if division & 0x8000 or not division:
        raise MidiError('This MIDI file has no beats.')
    notes, tempos, names, programs, i, last = {}, [], {}, {}, 8 + size, 0
    for n in range(count):
        if d[i:i + 4] != b'MTrk':
            break
        length = struct.unpack('>I', d[i + 4:i + 8])[0]
        i += 8
        try:
            last = max(last, _track(d, i, min(i + length, len(d)), n, notes, tempos, names, programs))
        except (IndexError, MidiError):
            pass                                        # keep what was readable
        i += length
    if not notes:
        raise MidiError('There are no notes in this MIDI file.')
    places, at, speed = [(0, 0.0, 500000)], 0.0, 500000     # tempo changes: ticks, seconds, microseconds per beat
    for t, v in sorted(tempos):
        at += (t - places[-1][0]) * speed / division / 1e6
        speed = v or speed
        if t == places[-1][0]:
            places.pop()
        places.append((t, at, speed))
    ticks = [p[0] for p in places]

    def seconds(t):
        t0, s0, v = places[max(0, bisect_right(ticks, t) - 1)]
        return s0 + (t - t0) * v / division / 1e6
    end = max(b for v in notes.values() for _, b, _, _ in v)
    voices = [dict(name=names.get(n, ''), program=programs.get((n, ch), 0), drums=ch == 9,
                   notes=sorted((round(seconds(a), 4), round(seconds(b), 4), p, v) for a, b, p, v in found))
              for (n, ch), found in sorted(notes.items())]
    return dict(voices=voices, beats=[round(seconds(b * division), 4) for b in range(end // division + 2)], seconds=round(seconds(end), 2))


# ------------------------------------------------------------------ which notes are the tune?
INSTRUMENTS = ('Piano', 'Bells', 'Organ', 'Guitar', 'Bass', 'Strings', 'Choir', 'Brass', 'Woodwind', 'Flute', 'Synth lead', 'Synth pad', 'Effect', 'Folk instrument')
LEAD = ('melod', 'vocal', 'voice', 'voc', 'lead', 'sing', 'gesang', 'canto', 'chant')


def line(notes, top=True):
    """One note at a time out of chords: the highest line (or the lowest one)."""
    out, sign, i = [], 1 if top else -1, 0
    while i < len(notes):
        j = i + 1
        while j < len(notes) and notes[j][0] - notes[i][0] < 0.03:
            j += 1
        a = notes[i][0]
        _, b, p, _ = max(notes[i:j], key=lambda n: (sign * n[2], n[1]))
        i = j
        if out:
            last = out[-1]
            if last[1] - a > 0.06 and sign * p < sign * last[2]:
                continue                                    # accompaniment under a note that is still ringing
            last[1] = min(last[1], a)
        if b - a >= 0.04:
            out.append([a, b, p])
    return [n for n in out if n[1] - n[0] >= 0.04]


def _roll(notes, n, rate=20):
    r = [0] * n
    for a, b, p, *_ in notes:
        for i in range(max(0, int(a * rate)), min(n, int(b * rate) + 1)):
            r[i] = p
    return r


def tune(song, heard=None):
    """The best voices for the melody (best first), filling for long rests and bass of a MIDI file.

    heard = melody notes found in the recording, already moved to the times of this file. The voice that agrees best
    with them is the melody. Without a recording the names and the shape of the voices have to do.
    """
    n = int(song['seconds'] * 20) + 2
    voices = [v for v in song['voices'] if not v['drums'] and v['program'] < 112 and v['notes']]
    if not voices:
        raise MidiError('This MIDI file has only drums.')
    known = _roll(heard, n) if heard else None
    ranked = []
    for k, v in enumerate(voices):
        top = line(v['notes'])
        if not top:
            continue
        r = _roll(top, n)
        time = sum(1 for p in r if p)
        middle = sum(p for p in r if p) / max(1, time)
        chords = 1 - len(top) / len(v['notes'])
        name = v['name'].lower()
        shape = 0.3 * min(1, time / n / 0.5) - 0.02 * max(0, 60 - middle) - 0.015 * max(0, middle - 84) - 0.15 * chords
        shape += 0.35 * any(w in name for w in LEAD) - 0.6 * (32 <= v['program'] < 40 or 'bass' in name)
        moves = sum(1 for x, y in zip(top, top[1:]) if x[2] != y[2]) / len(top)
        shape += 0.2 * moves
        agree = 0
        if known:
            both = sum(1 for x, y in zip(r, known) if x and y)
            same = sum(1 for x, y in zip(r, known) if x and y and (x - y) % 12 == 0)
            total = sum(1 for y in known if y)
            agree = 2 * same / max(1, both + total)
        ranked.append((shape, k, top, agree))
    if not ranked:
        raise MidiError('This MIDI file has no melody.')
    sure = max(x[3] for x in ranked)                        # rap and noise agree with nothing: then only the shape counts
    if sure >= 0.3:
        ranked = [(0.35 * x[0] + 1.6 * x[3], *x[1:]) for x in ranked]
    ranked.sort(key=lambda x: (-x[0], x[1]))
    lead = voices[ranked[0][1]]

    def bassness(v):
        r = [p for p in _roll(line(v['notes'], False), n) if p]
        return (32 <= v['program'] < 40) * 1.0 + ('bass' in v['name'].lower()) * 0.5 + 0.6 * len(r) / n - 0.05 * max(0, sum(r) / max(1, len(r)) - 48)
    others = [v for v in voices if v is not lead]
    low = max(others, key=bassness) if others else None
    if low and sum(x[2] for x in low['notes']) / len(low['notes']) > 60:
        low = None
    bass = line(low['notes'], False) if low else []
    fill = line(sorted(x for v in voices if v is not low for x in v['notes']))
    small = lambda v: [[round(a, 3), round(b, 3), p] for a, b, p in v]
    names, out = {}, []
    for _, k, top, _ in ranked[:7]:
        name = voices[k]['name'][:30] or INSTRUMENTS[voices[k]['program'] // 8]
        names[name] = names.get(name, 0) + 1
        out.append(dict(name=name + (f' {names[name]}' if names[name] > 1 else ''), notes=small(top)))
    return dict(voices=out, fill=small(fill), bass=small(bass), agree=round(sure, 3))
