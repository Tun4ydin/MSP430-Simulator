"""The CENG 329 instrument: one MSP430G2553, 8 keys, 8 note LEDs and two passive buzzers.

The chip runs the real firmware (firmware/instrument.asm) on the normal simulator core. This file only
models what is connected to the pins (see the pin table at the top of the .asm file):

  note lines    line -- LED -- 1k -- LEDCOM,  line -- key -- 1k -- KEYCOM
  mode lines    FREE has only an LED, REC and PLAY have an LED and a button like the notes
  GAME          button from its own pin to GND
  buzzers       each one between its timer output and GND, with 220 ohm

No GUI code here, so tests can use it directly.
"""
from array import array
from pathlib import Path

from .asm import assemble
from .cpu import MSP430

CLOCK = 1_000_000                 # the chip runs at 1 MHz
SAMPLE = 32                       # cycles per audio sample
RATE = CLOCK // SAMPLE            # 31250 Hz
AMPLITUDE = 11000                 # sample value of 3.3 V on one buzzer

P1, P2 = 'p1', 'p2'
NOTES = [(P1, 0), (P1, 1), (P1, 2), (P2, 3), (P1, 4), (P1, 5), (P1, 6), (P1, 7)]
MODES = {'FREE': (P2, 5), 'REC': (P2, 6), 'PLAY': (P2, 7)}
LINES = NOTES + list(MODES.values())            # LED n is on line n: 0-7 notes, 8 FREE, 9 REC, 10 PLAY
CONTACTS = {**{k: k for k in range(8)}, 'rec': 9, 'play': 10}     # key or button -> its line
LEDCOM, KEYCOM = (P2, 0), (P2, 2)
GAME = (P1, 3)
BUZZERS = [(P2, 1), (P2, 4)]
LED_OHMS = KEY_OHMS = 1000
BUZZER_OHMS = 220


class FirmwareError(Exception):
    pass


class Instrument:
    def __init__(self, path):
        self.path = Path(path)
        self.cpu = MSP430()
        self.cpu.p1.set_input(3, None)          # bare chip: no external pull-up on P1.3
        self.symbols = {}
        self.held = 0                           # pressed contacts, one bit per line
        self.lit = 0                            # LEDs that conduct right now, one bit per line
        self.warnings = set()                   # things a real circuit would not like
        for port in (self.cpu.p1, self.cpu.p2):
            port.listeners.append(self._pins_changed)
        self.reload()

    # --- firmware ---
    def reload(self):
        """Assemble the file again and power the circuit up."""
        try:
            text = self.path.read_text(encoding='utf-8')
        except OSError as e:
            raise FirmwareError(f'Cannot read {self.path}: {e.strerror}')
        res = assemble(text)
        if res.errors:
            raise FirmwareError(f'{self.path.name}:\n' + '\n'.join(f'  line {n}: {m}' for n, m in res.errors[:12]))
        self.symbols = res.symbols
        self.fault = None
        self.time = 0
        self.lit_since = self.window = 0
        self.on_time = [0] * len(LINES)
        self.level = [0, 0]                     # voltage on each buzzer: 0 or 1 (3.3 V)
        self.edges = [[], []]                   # (cycle, level)
        self.sampler = [(0, 0, 0), (0, 0, 0)]   # time, level, area of the audio sample in progress
        self.warnings.clear()
        self.cpu.load(res.image)

    def reset(self):
        """The reset button S2 of the LaunchPad."""
        self.fault = None
        self.cpu._puc()

    def var(self, name, size=2):
        """Value of a firmware variable (from the .bss symbols)."""
        a = self.symbols.get(name)
        return None if a is None else sum(self.cpu.peek(a + i) << 8 * i for i in range(size))

    # --- pins ---
    def _drives(self, pin):
        """Output level of a pin, or None while it is an input."""
        port, bit = getattr(self.cpu, pin[0]), pin[1]
        return port.pins() >> bit & 1 if port.rg[2] >> bit & 1 else None

    def _pins_changed(self, port, late):
        now = self.cpu.cycles - late
        for n, pin in enumerate(BUZZERS):
            level = self._drives(pin) or 0
            if level != self.level[n]:
                self.level[n] = level
                self.edges[n].append((now, level))
        if late:                                # a timer pin moved: keys and LEDs are not affected
            return
        self._keys()
        lit = 0
        if self._drives(LEDCOM) == 0:
            for i, pin in enumerate(LINES):
                if self._drives(pin) == 1:
                    lit |= 1 << i
        if lit != self.lit:
            self._integrate(now)
            self.lit = lit

    def _keys(self):
        """A held key connects its line to KEYCOM; only a low KEYCOM can pull the line down."""
        low = self._drives(KEYCOM) == 0
        for i, (p, b) in enumerate(LINES):
            port = getattr(self.cpu, p)
            pulled = low and self.held >> i & 1
            if pulled and self._drives((p, b)) == 1:
                self.warnings.add('KEYCOM is low while a line of a pressed key is driven high')
            if (port.drv >> b & 1) != bool(pulled):
                port.set_input(b, 0 if pulled else None)

    def _integrate(self, now):
        d = now - self.lit_since
        for i in range(len(LINES)):
            if self.lit >> i & 1:
                self.on_time[i] += d
        self.lit_since = now

    # --- player: keys 0-7, buttons 'rec', 'play', 'game' ---
    def _contact(self, line, down):
        self.held = self.held | 1 << line if down else self.held & ~(1 << line)
        self._keys()

    def key(self, i, down):
        self._contact(CONTACTS[i], down)

    def button(self, name, down):
        if name == 'game':
            getattr(self.cpu, GAME[0]).set_input(GAME[1], 0 if down else None)
        else:
            self._contact(CONTACTS[name], down)

    # --- time ---
    def run(self, cycles):
        self.time += cycles
        cpu, t = self.cpu, self.time
        if self.fault:
            cpu.cycles = max(cpu.cycles, t)
            return
        cpu.stop = None
        step = cpu.step
        while cpu.cycles < t:
            step(t)
            if cpu.stop == 'sleep':
                cpu.stop = None
                cpu.tick(t - cpu.cycles)
            elif cpu.stop:
                self.fault = f'The program stopped: {cpu.stop} at 0x{cpu.r[0]:04X}'
                cpu.cycles = max(cpu.cycles, t)

    # --- results ---
    def leds(self):
        """Average on-time 0..1 of LEDs 0-7 (notes) and 8-10 (FREE, REC, PLAY) since the last call."""
        now = self.cpu.cycles
        self._integrate(now)
        span = max(now - self.window, 1)
        out = [min(t / span, 1.0) for t in self.on_time]
        self.on_time = [0] * len(LINES)
        self.window = now
        return out

    def voices(self):
        """Frequency (Hz) that the timer makes for buzzer 1 and buzzer 2, or None."""
        cpu, out = self.cpu, []
        for ch, reg in ((1, 4), (2, 5)):
            on = cpu.ta1.cctl[ch] & 0xF0 == 0x90 and cpu.r[reg]     # OUTMOD_4 | CCIE
            out.append(CLOCK / (2 * cpu.r[reg]) if on else None)
        return out

    def audio(self):
        """Signed 16-bit samples of the voltage on [buzzer 1, buzzer 2] since the last call."""
        return [self._samples(n) for n in (0, 1)]

    def _samples(self, n):
        end = self.time - self.time % SAMPLE
        todo = [e for e in self.edges[n] if e[0] < end]
        self.edges[n] = self.edges[n][len(todo):]
        out, (t, level, area) = array('h'), self.sampler[n]
        for at, new in todo + [(end, None)]:
            at = max(at, t)
            first = min(at, t - t % SAMPLE + SAMPLE)        # finish the sample that has been started
            if t % SAMPLE:
                area += level * (first - t)
                t = first
                if t % SAMPLE == 0:
                    out.append(AMPLITUDE * area // SAMPLE)
                    area = 0
            if t < at:
                k = (at - t) // SAMPLE                      # whole samples at a constant level
                if k:
                    out.extend(array('h', [AMPLITUDE * level]) * k)
                    t += k * SAMPLE
                area += level * (at - t)
                t = at
            if new is not None:
                level = new
        self.sampler[n] = t, level, area
        return out

    def faults(self):
        return ([self.fault] if self.fault else []) + sorted(self.warnings)
