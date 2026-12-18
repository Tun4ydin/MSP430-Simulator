"""Buzzer sesleri, canli: simulatordeki iki timer cikisinin frekansini hoparlorden calar.

Gercek devrede iki pasif manyetik buzzer kare dalga ile surulur. Burada da her buzzer bir kare dalgadir
(tek harmonikler, 1/k genlik); manyetik buzzer'in ~2.4 kHz civarindaki rezonansi o bolgedeki harmonikleri
one cikarir, bu yuzden dusuk notalar gercekteki gibi "vizildar". Harmonikler 9 kHz'de kesilir (aliasing yok).
Nota degisiminde faz surekli kalir; acma/kapama 3 ms rampa ile yapilir (tik sesi olmaz).

Arka uclar (harici bagimlilik zorunlu degil):
  1. sounddevice + numpy kuruluysa: dusuk gecikmeli ses akisi (~10-20 ms)
  2. ffplay (FFmpeg) PATH'te ise: ham PCM borusu (~100 ms gecikme, saf Python sentez)
  3. hicbiri yoksa: sessiz (frekanslar yalnizca ekranda gorunur)
"""
import math
import shutil
import subprocess
import threading
import time

RESONANCE, RES_WIDTH = 2400.0, 900.0      # manyetik pasif buzzer (12 mm, tipik)
MAX_HARMONIC_HZ = 9000.0
RAMP_S = 0.003


def harmonics(f):
    """Kare dalganin tek harmonikleri ve kazanclari: [(k, kazanc)]."""
    out = []
    k = 1
    while k * f < MAX_HARMONIC_HZ:
        res = 0.35 + 0.65 / (1.0 + ((k * f - RESONANCE) / RES_WIDTH) ** 2)
        out.append((k, 4 / math.pi / k * res))
        k += 2
    return out or [(1, 4 / math.pi)]


class _Voice:
    __slots__ = ('phase', 'amp', 'last')

    def __init__(self):
        self.phase, self.amp, self.last = 0.0, 0.0, 440.0


class Synth:
    """Iki buzzer'in karisimi. freqs = [A, B] (Hz veya None); render() ses blogu uretir."""

    def __init__(self, rate, volume=0.3):
        self.rate, self.volume = rate, volume
        self.freqs = [None, None]
        self.voices = [_Voice(), _Voice()]

    def render(self, frames):
        """numpy dizisi (float, -1..1)."""
        import numpy as np
        n = np.arange(1, frames + 1)
        out = np.zeros(frames)
        step = 1.0 / (RAMP_S * self.rate)
        for v, f in zip(self.voices, list(self.freqs)):
            if f:
                v.last = f
            goal = 1.0 if f else 0.0
            if not f and v.amp <= 0.0:
                continue
            lo, hi = min(v.amp, goal), max(v.amp, goal)
            env = np.clip(v.amp + (step if goal > v.amp else -step) * n, lo, hi)
            ph = v.phase + v.last / self.rate * n
            w = np.zeros(frames)
            for k, g in harmonics(v.last):
                w += g * np.sin(2 * np.pi * k * ph)
            out += env * w
            v.phase, v.amp = float(ph[-1] % 1.0), float(env[-1])
        return np.clip(out * 0.5 * self.volume, -1.0, 1.0)

    def render_py(self, frames):
        """numpy olmadan: basit kare dalga (ffplay arka ucu icin), int16 bayt dizisi."""
        buf = bytearray()
        step = 1.0 / (RAMP_S * self.rate)
        vs = list(zip(self.voices, list(self.freqs)))
        for v, f in vs:
            if f:
                v.last = f
        amp = 0.5 * self.volume * 0.8 * 32767
        for _ in range(frames):
            s = 0.0
            for v, f in vs:
                goal = 1.0 if f else 0.0
                if v.amp < goal:
                    v.amp = min(goal, v.amp + step)
                elif v.amp > goal:
                    v.amp = max(goal, v.amp - step)
                if v.amp:
                    v.phase = (v.phase + v.last / self.rate) % 1.0
                    s += v.amp * (1.0 if v.phase < 0.5 else -1.0)
            buf += int(max(-32767, min(32767, s * amp))).to_bytes(2, 'little', signed=True)
        return bytes(buf)


class Audio:
    """set(a_hz, b_hz) ile guncellenir. backend: 'sounddevice' | 'ffplay' | 'sessiz'."""

    def __init__(self, volume=0.3, prefer=None):
        self.backend = 'sessiz'
        self.synth = None
        self._stream = self._proc = self._thread = None
        self._stop = threading.Event()
        if prefer in (None, 'sounddevice') and self._start_sounddevice(volume):
            return
        if prefer in (None, 'ffplay') and shutil.which('ffplay'):
            self._start_ffplay(volume)

    def _start_sounddevice(self, volume):
        try:
            import numpy  # noqa: F401
            import sounddevice as sd
            self.synth = Synth(44100, volume)

            def cb(outdata, frames, t, status):
                outdata[:, 0] = self.synth.render(frames)

            self._stream = sd.OutputStream(samplerate=44100, channels=1, dtype='float32', blocksize=256,
                                           latency='low', callback=cb)
            self._stream.start()
            self.backend = 'sounddevice'
            return True
        except Exception:
            self._stream = None
            return False

    def _start_ffplay(self, volume):
        rate = 22050
        try:
            self._proc = subprocess.Popen(
                ['ffplay', '-nodisp', '-loglevel', 'quiet', '-fflags', 'nobuffer', '-probesize', '32',
                 '-f', 's16le', '-ar', str(rate), '-ch_layout', 'mono', '-i', 'pipe:0'],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            return
        self.synth = Synth(rate, volume)
        self.backend = 'ffplay'
        chunk = 441                                   # 20 ms

        def feed():
            t_next = time.perf_counter()
            while not self._stop.is_set():
                try:
                    self._proc.stdin.write(self.synth.render_py(chunk))
                    self._proc.stdin.flush()
                except (BrokenPipeError, OSError, ValueError):
                    return
                t_next += chunk / rate
                time.sleep(max(0.0, t_next - time.perf_counter() - 0.06))   # ~60 ms onde kal

        self._thread = threading.Thread(target=feed, daemon=True)
        self._thread.start()

    def set(self, a_hz, b_hz):
        if self.synth:
            self.synth.freqs = [a_hz, b_hz]

    def mute(self):
        self.set(None, None)

    def close(self):
        self.mute()
        self._stop.set()
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        if self._proc is not None:
            try:
                self._proc.stdin.close()
            except OSError:
                pass
            self._proc.terminate()
            self._proc = None
