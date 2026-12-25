"""From notes to MSP430 song data (the format is described in firmware/instrument.asm).

The input is what listen.py found in the recording and match.py in a note file, the output is

  song   the part of the song that the instrument plays by itself: melody on buzzer 1, bass on buzzer 2
  game   the same melody for Follow the Lights, with the notes that the player has to press

A song is stored as {'list': [speed, part name, ...], 'parts': {part name: [step, ...]}}, a game also
has 'per' (points per LED). Standard library only.

Two ways to place the notes in time: on a fine grid of 25 ms, exactly as they were heard, or snapped to the beat. Then
one unit is a quarter, a sixth ... of a beat, and the speed of the song is the length of that unit in ticks.
"""
from bisect import bisect_right

UNIT = 5                        # ticks of 5 ms per time unit of a converted song: 25 ms
GAME_UNIT = 10                  # the game cannot hold notes over several steps, so its units are longer
TICK = 0.005
GAP = 4                         # SONG_GAP in the firmware: ticks of silence between two notes
HOLD = 63
FIRST, LAST = 45, 86            # La2 to Re6, the notes of SongHalf in the firmware
KEYS = (60, 62, 64, 65, 67, 69, 71, 72)
CUE = 0x40                      # G_KEY: the player plays this note
CUE_TIME = 110                  # ticks between two LEDs, at least
LONGEST = 90                    # seconds
HOLE = 2.0                      # seconds without singing that the instruments fill


def fold(p, low=FIRST, high=LAST):
    """Move a note by octaves until the buzzers can play it."""
    while p < low:
        p += 12
    while p > high:
        p -= 12
    return p


def clean(notes, shortest=0.07):
    """Repair single notes that were heard in the wrong octave and close tiny holes."""
    notes = [list(n) for n in notes if n[1] - n[0] >= shortest]
    pitches = [n[2] for n in notes]
    for i, n in enumerate(notes):
        near = sorted(pitches[max(0, i - 5):i] + pitches[i + 1:i + 6])
        if len(near) >= 4:
            middle = near[len(near) // 2]
            while n[2] - middle > 9:
                n[2] -= 12
            while middle - n[2] > 9:
                n[2] += 12
    for a, b in zip(notes, notes[1:]):
        if b[0] - a[1] < 0.06:
            a[1] = b[0]
    return notes


def fill_holes(notes, more, seconds):
    """Where the melody rests for long, other instruments fill the hole."""
    edges = [0.0] + [t for a, b, _ in notes for t in (a, b)] + [seconds]
    for end, start in zip(edges[::2], edges[1::2]):
        if start - end >= HOLE:
            notes = notes + [n for n in more if n[0] >= end + 0.15 and n[1] <= start - 0.15]
    return sorted(notes)


def view(heard, s):
    """Melody, bass, beats and length of the whole song for the chosen source."""
    if s['source'] == 'midi':
        f = heard['files'][s['file']]
        return dict(melody=fill_holes(f['voices'][s['voice']]['notes'], f['fill'], f['seconds']), bass=f['bass'], beats=f['beats'], seconds=f['seconds'])
    notes = heard['melody'][s['source']]
    if s['source'] == 'sung':
        notes = fill_holes(notes, heard['melody']['played'], heard['seconds'])
    return dict(melody=clean(notes), bass=clean(heard['bass'], 0.1), beats=heard.get('beats') or [], seconds=heard['seconds'])


def section(notes, start, length):
    """The notes between start and start + length, times counted from start."""
    out = []
    for a, b, p in notes:
        a, b = max(a - start, 0.0), min(b - start, length)
        if b - a >= 0.07:
            out.append((a, b, p))
    return out


def octave(notes):
    """Half steps (0, 12, -12 ...) that bring a melody to where the buzzers sound best."""
    def cost(s):
        return sum((max(0, 60 - p - s) + max(0, p + s - 84) + 0.15 * abs(p + s - 70)) * (b - a) for a, b, p in notes)
    return min(range(-48, 49, 12), key=lambda s: (cost(s), abs(s)))


def grid(notes, unit, least):
    """Times -> whole units, one note after the other."""
    size, out = unit * TICK, []
    for a, b, p in notes:
        a, b = round(a / size), round(b / size)
        if out and a < out[-1][0] + least:
            a = out[-1][0] + least                      # two notes in the same place: the second one waits
            if b - a < least:
                continue
        if out:
            out[-1][1] = min(out[-1][1], a)
        out.append([a, max(b, a + least), p])
    return out


def tidy_bass(low, high, reach=2):
    """Bass notes that start or end almost together with the melody do so exactly. Saves steps as well."""
    edges = sorted({t for a, b, _ in high for t in (a, b)})
    near = lambda t: min((e for e in edges if abs(e - t) <= reach), key=lambda e: abs(e - t), default=t)
    out = []
    for a, b, p in low:
        a, b = near(a), near(b)
        if out:
            a = max(a, out[-1][1])
        if b - a >= (3 if reach else 1):
            out.append([a, b, p])
    for x, y in zip(out, out[1:]):
        if y[0] - x[1] <= 2 * reach:
            x[1] = y[0]
    return out


class Beat:
    """Turns seconds into units that are a fraction of a beat, and knows how long the units are."""

    def __init__(self, beats, start, end, notes, exact):
        self.beats = beats
        first, last = max(0, bisect_right(beats, start) - 1), min(len(beats) - 1, bisect_right(beats, end) + 1)
        phases = [self.at(t) for t, _, _ in notes]
        size = sorted(y - x for x, y in zip(beats[first:last], beats[first + 1:last + 1]))[(last - first) // 2]

        def miss(g, off=0.0):                           # mean distance to the grid, in units
            return sum(abs(p * g - off - round(p * g - off)) for p in phases) / max(1, len(phases))
        self.off = 0.0
        if exact:                                       # a note file: the first grid on which almost all notes are
            def fits(g):
                far = sorted(abs(p * g - round(p * g)) / g * size for p in phases)
                return not far or far[int(0.95 * (len(far) - 1))] < 0.02
            self.per = next((g for g in (4, 6, 8, 12) if fits(g)), 0)
            self.good = bool(self.per)
            self.per = self.per or min((4, 6, 8), key=lambda g: miss(g) + 0.02 * g)
        else:                                           # a recording: all notes may be a little late or early
            best = {g: min((miss(g, k / 12), k / 12) for k in range(-5, 6)) for g in (4, 6)}
            self.per = 6 if best[6][0] < 0.75 * best[4][0] else 4
            self.good, self.off = best[self.per][0] < 0.2, best[self.per][1]
        self.start = self.unit(start)
        self.speeds = self.tempo(first, last)
        if exact:                                       # very short units cannot have the right speed: 5.5 ticks do not exist
            wanted = size / self.per / TICK
            self.good = self.good and abs(round(wanted) / wanted - 1) < 0.04

    def at(self, t):
        """Time -> number of beats, with the part of the running beat."""
        i = max(0, min(len(self.beats) - 2, bisect_right(self.beats, t) - 1))
        return i + (t - self.beats[i]) / (self.beats[i + 1] - self.beats[i])

    def unit(self, t):
        return round(self.at(t) * self.per - self.off)

    def tempo(self, first, last):
        """[(unit, ticks per unit), ...]: a new speed only when the song really gets faster or slower."""
        ticks = []
        for i in range(first, last):
            near = sorted(y - x for x, y in zip(self.beats[max(0, i - 4):i + 5], self.beats[max(0, i - 4) + 1:i + 6]))
            ticks.append(near[len(near) // 2] / self.per / TICK)
        limit = 0.08
        while True:
            out = []
            i = 0
            while i < len(ticks):
                j = i + 1
                while j < len(ticks) and abs(ticks[j] / ticks[i] - 1) <= limit:
                    j += 1
                speed = sorted(ticks[i:j])[(j - i) // 2]
                if not out or abs(speed / out[-1][1] - 1) > limit:
                    out.append(((first + i) * self.per - self.start, speed))
                i = j
            if len(out) <= 10:
                return [(u, max(4, min(255, round(v)))) for u, v in out]
            limit *= 1.5

    def grid(self, notes, least):
        least, out = max(1, -(-least // self.speeds[0][1])), []
        for a, b, p in notes:
            a, b = self.unit(a) - self.start, self.unit(b) - self.start
            if out and a <= out[-1][0]:
                if b <= out[-1][1] or a < 0:
                    continue
                a = out[-1][0] + 1                      # two notes in the same place: the second one waits
            if out:
                out[-1][1] = min(out[-1][1], a)
            out.append([max(0, a), max(b, a + least), p])
        for x, y in zip(out, out[1:]):
            x[1] = min(x[1], y[0])
        return [n for n in out if n[1] > n[0]]


def move(speeds, begin):
    """The same speeds when the song starts at unit begin."""
    now = [v for u, v in speeds if u <= begin][-1:] or [speeds[0][1]]
    return [(0, now[0])] + [(u - begin, v) for u, v in speeds if u > begin]


def ticks_at(speeds, unit):
    """Ticks from the start of the song to a unit."""
    total = 0
    for (u, v), (after, _) in zip(speeds, speeds[1:] + [(1 << 30, 0)]):
        total += max(0, min(unit, after) - u) * v
    return total


def pack(words, speeds, free):
    """Steps [(unit, word), ...] -> list and parts. A part ends where the speed changes, if no note is held there."""
    out, parts, todo = [], {}, list(speeds)
    late = 0
    for u, w in words:
        if todo and u >= todo[0][0] and (not parts or free(w) or u - todo[0][0] > late):
            while len(todo) > 1 and u >= todo[1][0]:
                todo.pop(0)
            name = chr(65 + len(parts))
            out += [todo.pop(0)[1], name]
            parts[name] = []
            late = 24
        parts[name].append(w)
    return dict(list=out, parts=parts)


def steps(high, low):
    """Two voices on the grid -> [(unit, step word), ...]."""
    times = sorted({t for a, b, _ in high + low for t in (a, b)})
    words = []

    def voice(notes, t):
        for a, b, p in notes:
            if a == t:
                return p - FIRST + 1
            if a < t < b:
                return HOLD
        return 0
    for t, end in zip(times, times[1:]):
        one, two = voice(high, t), voice(low, t)
        while t < end:
            n = min(end - t, 15)
            words.append((t, n << 12 | two << 6 | one))
            t += n
            one, two = one and HOLD, two and HOLD
    return words


def song_of(high, low, speeds):
    if not high and not low:
        return None, 0
    begin = min(n[0] for n in high + low)                   # do not start with silence
    back = lambda v: [(a - begin, b - begin, p) for a, b, p in v]
    song = pack(steps(back(high), back(low)), move(speeds, begin), lambda w: w & 63 != HOLD and w >> 6 & 63 != HOLD)
    ringing = [0, 0]
    for part in song['parts'].values():                     # a part cannot start with a held note: strike it again
        w = part[0]
        if w & 63 == HOLD:
            w = w & ~63 | ringing[0]
        if w >> 6 & 63 == HOLD:
            w = w & ~(63 << 6) | ringing[1] << 6
        part[0] = w
        for w in part:
            ringing = [n if n != HOLD else r for n, r in zip((w & 63, w >> 6 & 63), ringing)]
    return song, begin


def game_of(notes, speeds):
    """The melody with exactly 8, 16, 24 or 32 notes for the player, or None if it has too few.

    The player has only the eight natural notes, so the melody may move by a few half steps.
    """
    if not notes:
        return None
    when = [ticks_at(speeds, a) for a, _, _ in notes]
    until = [ticks_at(speeds, b) for _, b, _ in notes]

    def spaced(ns):                                     # most cues that fit, taking each as early as possible
        n, last = 0, -CUE_TIME
        for t, (_, _, p) in zip(when, ns):
            if p in KEYS and t - last >= CUE_TIME:
                n, last = n + 1, t
        return n
    ways = []
    for s in range(-18, 19):
        ns = [(a, b, fold(p + s)) for a, b, p in notes]
        ways.append((min(spaced(ns), 40) - 0.3 * abs(s), -abs(s), s))
    s = max(ways)[2]
    ns = [(a, b, fold(p + s)) for a, b, p in notes]
    most = spaced(ns)
    per = min(4, most // 8, max(1, int((until[-1] - when[0]) * TICK / 0.8) // 8))
    if not per:
        return None
    want = 8 * per
    can = [i for i, n in enumerate(ns) if n[2] in KEYS]
    # table[j][k]: best way to choose k + 1 cues when the last one is can[j]; best[j][k]: the same for can[0..j]
    table, best = [], []
    q = -1
    for j, i in enumerate(can):
        w = 10 + min(until[i] - when[i], 200) / 10      # long notes are nicer to press
        while when[i] - when[can[q + 1]] >= CUE_TIME:
            q += 1
        row = [(w, None)] + [None] * (want - 1)
        if q >= 0:
            for k in range(1, want):
                if best[q][k - 1]:
                    row[k] = (best[q][k - 1][0] + w, best[q][k - 1][1])
        table.append(row)
        old = best[-1] if best else [None] * want
        best.append([(r[0], j) if r and (not o or r[0] > o[0]) else o for r, o in zip(row, old)])
    chosen, j = set(), best[-1][want - 1][1]
    for k in range(want - 1, -1, -1):
        chosen.add(can[j])
        j = table[j][k][1]
    first, last = min(chosen), max(chosen)              # not too long before the first and after the last LED
    while first and (when[min(chosen)] - when[first - 1]) * TICK <= 2:
        first -= 1
    while last + 1 < len(ns) and (until[last + 1] - when[max(chosen)]) * TICK <= 3:
        last += 1
    begin = ns[first][0]
    words, t = [], begin
    for i in range(first, last + 1):
        a, b, p = ns[i]
        while a > t:                                    # rest
            n = min(a - t, 15)
            words.append((t - begin, n << 12))
            t += n
        n = min(b - a, 15)
        words.append((a - begin, n << 12 | (CUE if i in chosen else 0) | (p - FIRST + 1)))
        t = a + n
    return dict(per=per, **pack(words, move(speeds, begin), lambda w: True))


def best_start(notes, seconds, length):
    """Where the most melody is: a first guess for the part of the song to use."""
    if seconds <= length:
        return 0.0
    best = max((sum(max(0, min(b, s + length) - max(a, s)) for a, b, _ in notes), -s) for s in range(0, int(seconds - length) + 1))
    s = -best[1]
    first = min((a for a, _, _ in notes if a >= s), default=s)      # begin with a note, not inside one
    return round(min(first, seconds - length), 2)


def first_settings(heard):
    """A note file that fits the recording is better than anything that can be heard in it."""
    source = 'midi' if heard.get('files') else 'sung' if heard['sung'] else 'played'
    s = dict(source=source, file=0, voice=0, length=40.0, start=0.0, shift=0, bass=True)
    v = view(heard, s)
    s['length'] = min(40.0, v['seconds'])
    lead = heard['files'][0]['voices'][0]['notes'] if source == 'midi' else v['melody']
    s['start'] = best_start(lead, v['seconds'], s['length'])
    s['snap'] = source == 'midi' or bool(heard.get('steady'))
    return s


def here(f, t):
    """A moment of a note file -> the same moment of the recording."""
    m = f.get('map')
    if not m:
        return t
    i = max(1, min(len(m) - 1, bisect_right([p[0] for p in m], t)))
    (a, x), (b, y) = m[i - 1], m[i]
    return x + (t - a) * (y - x) / (b - a) if b > a else x


def there(f, t):
    """A moment of the recording -> the same moment of a note file."""
    return here(dict(map=[[b, a] for a, b in f['map']]), t) if f.get('map') else t


def pace(heard, s):
    """Note files are often a little faster or slower than the recording: length in the recording / length in the file."""
    x, y = (in_recording(heard, s, t) for t in (s['start'], s['start'] + s['length']))
    rate = s['source'] == 'midi' and heard['files'][s['file']].get('pace') or (y - x) / s['length']
    return rate if 0.75 < rate < 1.33 else 1.0


def in_recording(heard, s, t):
    return here(heard['files'][s['file']], t) if s['source'] == 'midi' else t


def renew(heard, old, before):
    """First settings for a song that now has beats and note files, with the part that was chosen before (old, in before)."""
    s = first_settings(heard)
    if not old:
        return s
    s['bass'], s['length'] = old['bass'], old['length']
    t = in_recording(before, old, old['start'])
    if s['source'] != 'midi':
        return check({**s, 'source': old['source'], 'start': t, 'shift': old['shift']}, heard)
    start = there(heard['files'][0], t)
    if abs(in_recording(heard, dict(s, start=start), start) - t) < 5 and start + 5 < heard['files'][0]['seconds']:
        s['start'] = start                              # otherwise this part is not in the note file
    return check(s, heard)


def loudness(heard, s):
    """The picture behind the notes, on the time line of the chosen source."""
    level = heard['level']
    if s['source'] != 'midi' or not level:
        return level
    f = heard['files'][s['file']]
    at = [here(f, i / 600 * f['seconds']) / heard['seconds'] for i in range(600)]
    return [level[int(x * len(level))] if 0 <= x < 1 else 0 for x in at]


def check(s, heard, old=None):
    """Settings from the page -> safe values. The chosen part stays the same when the source changes."""
    number = lambda k, low, high: min(max(float(s[k]), low), high)
    files = heard.get('files') or []
    s = dict(s)
    sources = ['midi'] * bool(files) + [k for k in ('sung', 'played') if heard['melody'].get(k) is not None]
    if s['source'] not in sources:
        s['source'] = sources[0]
    s['file'] = int(number('file', 0, max(0, len(files) - 1)))
    voices = files[s['file']]['voices'] if files else [0]
    if old and s['file'] != old['file']:
        s['voice'] = 0
    s['voice'] = int(number('voice', 0, len(voices) - 1))
    if old and (s['source'] == 'midi', s['file']) != (old['source'] == 'midi', old['file']):
        t = in_recording(heard, old, old['start'])
        s['start'] = there(files[s['file']], t) if s['source'] == 'midi' else t
    seconds = view(heard, s)['seconds']
    length = number('length', 5, min(LONGEST, max(5, seconds)))
    return dict(source=s['source'], file=s['file'], voice=s['voice'], length=round(length, 2),
                start=round(number('start', 0, max(0, seconds - length)), 2),
                shift=int(number('shift', -12, 12)), bass=bool(s['bass']), snap=bool(s['snap']))


def arrange(heard, s):
    """Everything the firmware needs for one song. 'song' is None when there is nothing to play. 'sync' tells the page
    which part of the recording belongs to it: [start, seconds of the recording per second of the song]."""
    v, rate = view(heard, s), pace(heard, s)
    high, low = ([(a * rate, b * rate, p) for a, b, p in section(v[k], s['start'], s['length'])] for k in ('melody', 'bass'))
    up = octave(high) + s['shift']
    high = [(a, b, fold(p + up)) for a, b, p in high]
    low = [(a, b, fold(p + s['shift'], FIRST, FIRST + 11)) for a, b, p in low] if s['bass'] else []
    beat = None
    if s['snap'] and len(v['beats']) > 8 and high + low:
        whole = lambda notes: [(a + s['start'], b + s['start'], p) for a, b, p in notes]
        beats = [s['start'] + (b - s['start']) * rate for b in v['beats']]
        beat = Beat(beats, s['start'], s['start'] + s['length'] * rate, whole(high or low), s['source'] == 'midi')
        if s['source'] == 'midi' and not beat.good:         # played by hand, not on any grid
            beat = None
    if beat:
        fine = beat.grid(whole(high), 14)
        song, begin = song_of(fine, tidy_bass(beat.grid(whole(low), 20), fine, 0), beat.speeds)
        game = game_of(fine, beat.speeds)
        begin = min(n[0] for n in high + low)
    else:
        fine = grid(high, UNIT, 3)
        song, begin = song_of(fine, tidy_bass(grid(low, UNIT, 4), fine), [(0, UNIT)])
        begin *= UNIT * TICK
        game = game_of(grid(high, GAME_UNIT, 2), [(0, GAME_UNIT)])
    sync = [round(in_recording(heard, s, s['start']), 3), 1.0]
    if song:
        long = max(n[1] for n in high + low) - begin        # and after the rounding of the speed:
        sync = [round(max(0.0, in_recording(heard, s, s['start'] + begin / rate)), 3), round(min(1.5, max(0.67, long / max(0.5, max(n[1] for n in sum(play(song), []))))), 4)]
    return dict(song=song, game=game, sync=sync, pace=round(rate, 4), snapped=bool(beat))


def play(song):
    """What the two buzzers do: [[start, end, MIDI number], ...] for each, in seconds.

    It reads the finished step words like the firmware does, so the preview shows the real result.
    """
    voices, t, unit = [[], []], 0, UNIT
    line = []
    for item in song['list']:
        if isinstance(item, int):
            unit = item
        else:
            line += [(w, unit) for w in song['parts'][item]]
    for w, unit in line:
        n = (w >> 12) * unit
        for v, note in zip(voices, (w & 63, w >> 6 & 63)):
            if note == HOLD:
                if v and v[-1][1] == t:
                    v[-1][1] = t + n
            elif note:
                v.append([t, t + n, note + FIRST - 1])
        t += n
    return [[[round(a * TICK, 3), round((b - GAP) * TICK, 3), p] for a, b, p in v] for v in voices]


def size(song):
    """Bytes of flash memory, with the 0 at the end of every list."""
    return 2 * (len(song['list']) + 1 + ('per' in song) + sum(len(p) + 1 for p in song['parts'].values()))
