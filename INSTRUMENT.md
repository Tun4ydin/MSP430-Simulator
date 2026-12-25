# Eight-key instrument (CENG 329), branch `yigit-instrument`

This branch is separate from `ceng329-instrument`. Both have their own firmware and their own `msp430sim/instrument.py`, so do not merge one into the other.

## Run it

```bash
python3 run.py --instrument
```

A page opens in the browser at http://127.0.0.1:8430. It can only be reached from this computer. Python 3.9 or newer is enough.

- **3D circuit** and **Simple keys**: play the instrument
- **Build it**: the breadboard build, one wire at a time (push buttons with two legs)
- **Songs**: choose the 8 built-in songs, or make them from MP3 and MIDI files

## Files

| Path | What |
|---|---|
| `firmware/instrument.asm` | the program for the MSP430G2553, for Code Composer Studio |
| `msp430sim/instrument*` | circuit, breadboard layout, 3D view and page |
| `msp430sim/cpu.py`, `asm.py` | added: Timer1_A, timer output pins, P1SEL2/P2SEL2, `.bss`, `.end` |
| `song_tool/` | the Songs page and the converter |

The part of the firmware between `;>>> SONGS` and `;<<< SONGS` is written by the Songs page. Do not edit it by hand.

## Converting your own songs

The instrument works without this. The Songs page has a button that installs the converter (about 1 GB) and the note collection (675 MB download). Your music, the collection and the backups stay on your computer: `.gitignore` keeps them out of the repository.

Note files come from the [Lakh MIDI Dataset](https://colinraffel.com/projects/lmd/) and [PDMX](https://zenodo.org/records/15571083), both CC BY 4.0.

## On the real board

Take the jumpers J6, J7, J8, RXD and TXD off the LaunchPad first. The pins are listed at the top of `firmware/instrument.asm`.
