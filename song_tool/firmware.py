"""Puts eight songs into firmware/instrument.asm.

Only the lines between the two marks are replaced. The new file is assembled first; it is not written
when it has an error or does not fit into the chip. The old file is kept in song_tool/backups.
"""
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIRMWARE = HERE.parent / 'firmware' / 'instrument.asm'
BACKUPS = HERE / 'backups'
sys.path[:0] = [str(HERE.parent / 'MSP430-Simulator'), str(HERE.parent)]     # next to the repository, or in it
from msp430sim.asm import assemble  # noqa: E402

BEGIN = ';>>> SONGS'
END = ';<<< SONGS'
KEYS = ('Do', 'Re', 'Mi', 'Fa', 'Sol', 'La', 'Si', 'high Do')
FLASH, TOP = 0xC000, 0xFFC0                         # the vectors are above TOP
TOO_BIG = 'The songs do not fit into the 16 KB of the MSP430G2553. Make some of them shorter.'
HEAD = BEGIN + ''' -----------------------------------------------------------------
; Written by song_tool: choose other songs there, changes made here get lost.
; A song is a list of parts, 0 = end. A number below 256 in the list sets the
; speed from there on, in ticks per unit. One step = one word:
;   bits 15-12  length in units
;   bits 11-6   second note = bass (0 = none)
;   bits 5-0    melody note (0 = rest)
; Note 63 = the last note of that buzzer keeps ringing (not in the first step
; of a part). Notes are numbered in half steps: 1 = La2 (110 Hz) ... 42 = Re6.
; Game: the first word is the number of points per LED in the score, the rest is
; a list like above. +40h (G_KEY) = the player plays this note.
'''


class FirmwareError(Exception):
    pass


def plain(text):
    """Text for an assembler comment: ASCII, one short line."""
    text = text.translate(str.maketrans({'ı': 'i', 'ß': 'ss', 'ø': 'o', 'Ø': 'O', 'æ': 'ae', 'ł': 'l', '’': "'", '–': '-'}))
    text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode()
    return ' '.join(re.sub(r'[^ -~]', ' ', text).split())[:60] or 'Song'


def words(label, values):
    """A .word list with at most 8 values per line."""
    values = [v if isinstance(v, str) else f'0{v:04X}h' for v in values] + ['0']
    lines = [values[i:i + 8] for i in range(0, len(values), 8)]
    return [f'{label + ":" if not i else "":<12}.word   {", ".join(line)}' for i, line in enumerate(lines)]


def data(label, song):
    items = [str(x) if isinstance(x, int) else label + x for x in song['list']]
    out = words(label, ([str(song['per'])] if 'per' in song else []) + items)
    for name, steps in song['parts'].items():
        out += words(label + name, steps)
    return out


def block(songs):
    """The assembly text for eight songs (None = this key has no song)."""
    out = [HEAD.rstrip('\n')]
    for i, s in enumerate(songs):
        by = s and s.get('by')
        out.append(f'; KEY {i} {KEYS[i]} = ' + (plain(s['name']) + (f'  ({plain(by)})' if by else '') if s else 'no song'))
    for label, kind, about in (('Song', 'song', 'with PLAY'), ('Game', 'game', 'in the game')):
        there = [bool(s and s.get(kind)) for s in songs]
        mask = sum(1 << i for i, x in enumerate(there) if x)
        out.append(f'{label}Keys:   .word   {mask:04X}h                       ; keys that have a song {about}')
        out.append(f'{label}List:   .word   ' + ', '.join(f'{label}{i}' if x else 'SongNone' for i, x in enumerate(there)))
    for i, s in enumerate(songs):
        for label, kind in (('Song', 'song'), ('Game', 'game')):
            if s and s.get(kind):
                out += data(f'{label}{i}', s[kind])
    return '\n'.join(out) + '\n'


def cut(text):
    """The firmware without its songs: (before, after)."""
    a, b = text.find(BEGIN), text.find(END)
    if a < 0 or b < a:
        raise FirmwareError(f'The marks "{BEGIN}" and "{END}" are missing in {FIRMWARE.name}.')
    return text[:a], text[b:]


def build(songs, text=None):
    """New firmware text and its size in bytes. Raises FirmwareError when it cannot work."""
    text = FIRMWARE.read_text(encoding='utf-8') if text is None else text
    before, after = cut(text)
    new = before + block(songs) + after
    result = assemble(new)
    if any('0xFFFF' in message for _, message in result.errors):
        raise FirmwareError(TOO_BIG)
    if result.errors:
        n, message = result.errors[0]
        raise FirmwareError(f'{FIRMWARE.name}, line {n}: {message}')
    end = max(a + len(d) for a, d in result.image.items() if FLASH <= a < TOP)
    if end > TOP:
        raise FirmwareError(TOO_BIG)
    return new, end - FLASH


def write(songs):
    """Build, keep a copy of the old file, then replace it in one move. Returns the size in bytes."""
    new, used = build(songs)
    old = FIRMWARE.read_text(encoding='utf-8')
    if new != old:
        BACKUPS.mkdir(exist_ok=True)
        (BACKUPS / time.strftime('instrument_%Y-%m-%d_%H-%M-%S.asm')).write_text(old, encoding='utf-8')
        for f in sorted(BACKUPS.glob('instrument_*.asm'))[:-20]:
            f.unlink()
        temp = FIRMWARE.with_suffix('.new')
        temp.write_text(new, encoding='utf-8')
        os.replace(temp, FIRMWARE)
    return used
