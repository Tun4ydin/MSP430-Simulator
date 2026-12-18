"""CENG 329 sekiz tuslu enstruman: LaunchPad'e jumper kablolarla bagli breadboard devresi.

Devre (329proje/docs/circuit.png):
  P1.0-P1.7  KEY1-KEY8 (Do Re Mi Fa Sol La Si Do'), GND'ye basan tuslar, MCU ic pull-up'lari
  P2.4 REC, P2.5 PLAY tuslari
  P2.0 SER, P2.2 SRCLK, P2.3 RCLK -> 74HC595 -> Q0-Q7 -> 330 ohm -> LED1-LED8
  P2.1 TA1.1 -> NPN -> buzzer A        P2.6 TA0.1 -> NPN -> buzzer B
  P2.7 -> 330 ohm -> durum LED'i
Bu dosya Tk gerektirmez: GUI, 3D gorunum ve testler ayni modeli kullanir.
"""
import math

KEYS = (('K1', 'Do', 0), ('K2', 'Re', 1), ('K3', 'Mi', 2), ('K4', 'Fa', 3),
        ('K5', 'Sol', 4), ('K6', 'La', 5), ('K7', 'Si', 6), ('K8', "Do'", 7))
FN_KEYS = (('REC', 'REC', 4), ('PLAY', 'PLAY', 5))
SER, SRCLK, RCLK, STAT = 0, 2, 3, 7                 # P2 bitleri
NOTE = ('C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B')

# Jumper kablolari: sinyal -> (LaunchPad header pini, renk). Header numaralari board3d.J1_MAP / J2_MAP ile ayni.
WIRES = {
    'KEY1': (('J1', 2), '#e53935'), 'KEY2': (('J1', 3), '#fb8c00'), 'KEY3': (('J1', 4), '#fdd835'),
    'KEY4': (('J1', 5), '#43a047'), 'KEY5': (('J1', 6), '#1e88e5'), 'KEY6': (('J1', 7), '#8e24aa'),
    'KEY7': (('J2', 14), '#9e9e9e'), 'KEY8': (('J2', 15), '#f5f5f5'),
    'SER': (('J1', 8), '#00acc1'), 'BUZ_A': (('J1', 9), '#ff7043'), 'SRCLK': (('J1', 10), '#7cb342'),
    'RCLK': (('J2', 11), '#5c6bc0'), 'REC': (('J2', 12), '#d81b60'), 'PLAY': (('J2', 13), '#00897b'),
    'BUZ_B': (('J2', 19), '#ffb300'), 'STAT': (('J2', 18), '#6d4c41'),
    '3V3': (('J1', 1), '#c62828'), 'GND': (('J2', 20), '#212121'),
}


def note_name(hz):
    """440 Hz -> 'A4'; esit yeduzenli en yakin nota ve sapmasi (cent)."""
    if not hz:
        return '', 0
    m = 69 + 12 * math.log2(hz / 440.0)
    n = round(m)
    return f'{NOTE[n % 12]}{n // 12 - 1}', round((m - n) * 100)


class Instrument:
    """Dis devre. Tuslar press()/release(); cikislar leds, status_led, buzzer('A'/'B')."""

    def __init__(self, cpu):
        self.cpu = cpu
        self.shift = 0              # 595 kaydirma register'i
        self.leds = 0               # 595 cikis latch'i (Q0 = LED1)
        self.held = set()
        self._prev = cpu.p2.pins()
        cpu.p2.listeners.append(self._p2_changed)

    def detach(self):
        for k in list(self.held):
            self.release(k)
        if self._p2_changed in self.cpu.p2.listeners:
            self.cpu.p2.listeners.remove(self._p2_changed)

    # --- 74HC595: SRCLK yukselen kenarda SER iceri kayar, RCLK yukselen kenarda cikislara kopyalanir
    def _p2_changed(self, port):
        now = port.pins() & port.rg[2]               # yalnizca cikis olarak surulen pinler
        rise = now & ~self._prev
        if rise >> SRCLK & 1:
            self.shift = (self.shift << 1 | now >> SER & 1) & 0xFF
        if rise >> RCLK & 1:
            self.leds = self.shift
        self._prev = now

    # --- tuslar: basili = pin GND'ye cekilir; birakinca pin yuzer (ic pull-up 1 yapar)
    @staticmethod
    def key_pin(name):
        for ref, _, bit in KEYS:
            if ref == name:
                return 'p1', bit
        for ref, _, bit in FN_KEYS:
            if ref == name:
                return 'p2', bit
        raise KeyError(name)

    def press(self, name):
        port, bit = self.key_pin(name)
        getattr(self.cpu, port).set_input(bit, 0)
        self.held.add(name)

    def release(self, name):
        port, bit = self.key_pin(name)
        # P1.3'te LaunchPad'in S1 butonu ve harici 47k pull-up'i da var (cpu.Port ext=0x08)
        getattr(self.cpu, port).set_input(bit, 1 if (port, bit) == ('p1', 3) else None)
        self.held.discard(name)

    # --- cikislar
    @property
    def status_led(self):
        p2 = self.cpu.p2
        return bool((p2.pins() & p2.rg[2]) >> STAT & 1) and not p2.rg[6] >> STAT & 1

    def buzzer(self, which):
        """Buzzer A (P2.1 = TA1.1) veya B (P2.6 = TA0.1) frekansi (Hz); sessizse None."""
        cpu, p2 = self.cpu, self.cpu.p2
        bit, timer = (1, cpu.ta1) if which == 'A' else (6, cpu.ta)
        sel, sel2, d = p2.rg[6], cpu.plain.v[0x42], p2.rg[2]
        if not (sel >> bit & 1 and d >> bit & 1) or sel2 >> bit & 1:
            return None                              # pin GPIO: kare dalga yok (transistor kapali/sabit)
        if which == 'B' and sel >> 7 & 1:
            return None                              # P2SEL.7 = 1: P2.6 XIN (kristal) modunda
        out = timer.output(1)
        return cpu.clock_hz() / out[0] if out else None

    def describe(self):
        """Durum satiri: LED'ler, buzzer'lar, durum LED'i."""
        leds = ''.join('●' if self.leds >> i & 1 else '·' for i in range(8))
        parts = [f'LED {leds}', f'durum {"●" if self.status_led else "·"}']
        for w in 'AB':
            hz = self.buzzer(w)
            parts.append(f'{w}: {note_name(hz)[0]} {hz:.1f} Hz' if hz else f'{w}: -')
        return '   '.join(parts)
