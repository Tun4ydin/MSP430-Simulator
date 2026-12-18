"""MSP-EXP430G2ET LaunchPad 3D gorunumu: saf Tkinter yazilim renderer'i (harici bagimlilik yok).

Geometri TI'nin kart tasarim dosyalarindan uretildi (board_g2et.py): parca yerlesimleri, kart kenari,
silkscreen ve padler gercek olculerdedir (mm). Simulatorun pin durumlari kart uzerinde gosterilir:
LED'ler (D1 yesil=P1.0, D2 kirmizi=P1.6, D3 RGB=P2.1/P2.3/P2.5), header pinleri ve DIP bacaklari
(lojik seviye), J101 TXD/RXD jumper'lari (UART trafigi). S1 (P1.3) ve S2 (RESET) tiklanabilir.

Bu dosyanin ust kismi (Scene, Camera, pin_states) Tk gerektirmez; test edilebilir.
"""
import math
import time

from . import board_g2et as B
from . import instrument as I

# ---------------------------------------------------------------- renkler
BG = '#23272e'
SHADOW = '#1a1d22'
PCB = '#b0151d'            # TI kirmizi lehim maskesi
PCB_EDGE = '#7d1a1e'
SILK = '#f4f4f0'
GOLD = '#d8b24e'           # ENIG pad / header pinleri
TIN = '#c9c9c9'
BLACK = '#18181a'
LIGHT = (-0.35, -0.5, 1.0)

LED_ON = {'green': '#3dff6e', 'red': '#ff2a1a', 'yellow': '#ffd21a'}
LED_OFF = {'green': '#c9dcc4', 'red': '#e2bcb6', 'yellow': '#e6dfb4'}
PIN_COL = {'out1': '#ff6d00', 'out0': '#2f6bff', 'in1': '#fff08a', 'in0': '#8f8f8f'}
FLASH = {'TXD': '#4fc3f7', 'RXD': '#7CFC7C'}
UPDATE_HZ = 12.5           # simulator -> model guncelleme hizi siniri (LED'ler icin yeterli)
OUTLINE_MIN_PX2 = 150.0    # tam karede yalnizca bu alandan buyuk yuzlere kenar cizgisi (dikis gizleme)


def _rgb(c):
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def _hex(r, g, b):
    return '#%02x%02x%02x' % (max(0, min(255, int(r))), max(0, min(255, int(g))), max(0, min(255, int(b))))


def shade(c, k):
    r, g, b = _rgb(c)
    return _hex(r * k, g * k, b * k)


def mix(a, b, t):
    (r1, g1, b1), (r2, g2, b2) = _rgb(a), _rgb(b)
    return _hex(r1 + (r2 - r1) * t, g1 + (g2 - g1) * t, b1 + (b2 - b1) * t)


def add(a, b, t):
    """Isik gibi toplamsal karisim: a + b*t."""
    (r1, g1, b1), (r2, g2, b2) = _rgb(a), _rgb(b)
    return _hex(r1 + r2 * t, g1 + g2 * t, b1 + b2 * t)


def _norm(v):
    n = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2) or 1.0
    return v[0] / n, v[1] / n, v[2] / n


_L = _norm(LIGHT)


def light_factor(n):
    return 0.52 + 0.48 * max(0.0, n[0] * _L[0] + n[1] * _L[1] + n[2] * _L[2])


# ---------------------------------------------------------------- pin haritalari
# LaunchPad standardi (SLAU772 Sekil 10 / sematik): header pin no -> sinyal
J1_MAP = {1: '3V3', 2: ('P1', 0), 3: ('P1', 1), 4: ('P1', 2), 5: ('P1', 3), 6: ('P1', 4), 7: ('P1', 5),
          8: ('P2', 0), 9: ('P2', 1), 10: ('P2', 2)}
J2_MAP = {20: 'GND', 19: ('P2', 6), 18: ('P2', 7), 17: 'TEST', 16: 'RST', 15: ('P1', 7), 14: ('P1', 6),
          13: ('P2', 5), 12: ('P2', 4), 11: ('P2', 3)}
J3_MAP = {21: '5V', 22: 'GND'}
# MSP430G2553 PDIP-20 (SLAU772 Sekil 4)
DIP_MAP = {1: 'DVCC', 2: ('P1', 0), 3: ('P1', 1), 4: ('P1', 2), 5: ('P1', 3), 6: ('P1', 4), 7: ('P1', 5),
           8: ('P2', 0), 9: ('P2', 1), 10: ('P2', 2), 11: ('P2', 3), 12: ('P2', 4), 13: ('P2', 5),
           14: ('P1', 6), 15: ('P1', 7), 16: 'RST', 17: 'TEST', 18: ('P2', 7), 19: ('P2', 6), 20: 'DVSS'}
# LED -> (renk, surucu pin(ler), jumper)
LEDS = {'D1': ('green', ('P1', 0), 'J6'), 'D2': ('red', ('P1', 6), 'J7'),
        'D3': ('rgb', (('P2', 1), ('P2', 3), ('P2', 5)), 'J8'),
        'D100': ('red', None, 'eZ-FET Mode'), 'D101': ('green', None, 'eZ-FET Power'),
        'D102': ('yellow', None, 'eZ-FET LDO')}


# CENG 329 enstruman breadboard'u (Scene(instrument=True)): kartin sagina, masaya konur
INST_LEDS = {f'L{i + 1}': ('red', None, f'LED{i + 1} ({I.KEYS[i][1]}), 74HC595 Q{i}') for i in range(8)}
INST_LEDS['LS'] = ('yellow', None, 'durum LED\'i (P2.7)')
INST_KEYS = [k[0] for k in I.KEYS] + [k[0] for k in I.FN_KEYS]
KEY_CAP = {ref: I.WIRES[f'KEY{i + 1}'][1] for i, ref in enumerate(INST_KEYS[:8])}
KEY_CAP.update(REC='#c62828', PLAY='#2e7d32')
KEYBOARD = dict(zip('asdfghjk', INST_KEYS[:8]), r='REC', p='PLAY')
TABLE_Z = -B.T - 10.0                    # masa: kartin lastik ayaklarinin alti
BB_X0, BB_X1, BB_Y0, BB_Y1 = 68.0, 200.0, 3.0, 77.0
BB_TOP = TABLE_Z + 8.5                   # breadboard ust yuzeyi
KEY_X = [80.0 + 13.0 * i for i in range(8)]
KEY_Y, LED_Y, RES_Y = 15.0, 29.0, 38.0
FN_POS = {'REC': (188.0, 15.0), 'PLAY': (188.0, 31.0)}
IC_POS, STAT_POS = (110.0, 58.0), (136.0, 58.0)
BUZ_POS = {'A': (160.0, 64.0), 'B': (184.0, 64.0)}
Q_POS = {'A': (160.0, 49.0), 'B': (184.0, 49.0)}
BUZ_GLOW = '#ff9100'


def sig_name(s):
    return f'{s[0]}.{s[1]}' if isinstance(s, tuple) else s


def pin_states(cpu):
    """{('P1', bit): (level, is_output)} -- GUI'deki I/O panelinin kullandigi mantikla ayni."""
    out = {}
    for name, port in (('P1', cpu.p1), ('P2', cpu.p2)):
        lv, dr = port.pins(), port.rg[2]
        for b in range(8):
            out[(name, b)] = (lv >> b & 1, dr >> b & 1)
    return out


def pin_class(state):
    lvl, out = state
    return ('out' if out else 'in') + str(lvl)


def led_levels(pins):
    """LED parlakliklari 0..1 (D3 icin (r, g, b))."""
    def br(sig):
        lvl, out = pins[sig]
        return 1.0 if lvl and out else 0.0
    return {'D1': br(('P1', 0)), 'D2': br(('P1', 6)),
            'D3': tuple(br(s) for s in LEDS['D3'][1])}


# ---------------------------------------------------------------- sahne (geometri)
class Box:
    """Konveks govde: yuzler (vertex indeksleri, normal, duzlem d, taban renk, isik carpani)."""
    __slots__ = ('faces', 'center', 'order', 'only', 'tag', 'detail')

    def __init__(self, faces, center, order, only, tag, detail=False):
        self.faces, self.center, self.order, self.only, self.tag = faces, center, order, only, tag
        self.detail = detail        # < 0.6 mm (uc kapaklari, bacaklar...): surukleme karelerinde cizilmez


class Group:
    __slots__ = ('name', 'side', 'boxes', 'lo', 'hi', 'label', 'free', 'base')

    def __init__(self, name, side):
        self.name, self.side, self.boxes = name, side, []
        self.free = self.base = False   # free: kartin disinda (breadboard); kartla derinlige gore siralanir
        self.lo, self.hi = [1e9] * 3, [-1e9] * 3
        self.label = None


class Scene:
    """Kartin tum 3D geometrisi. Koordinatlar mm; z=0 kartin ust yuzeyi, z=-T alt yuzey."""

    def __init__(self, instrument=False):
        self.instrument = instrument
        self.V = []                     # [(x, y, z)]
        self.groups = []
        self.decals = {'T': [], 'B': []}   # (kind, level, idx, color, width, role); idx -> VD[level]
        self.VD = {'lq': [], 'hq': []}     # yuzey detaylarinin vertexleri (lq: surukleme sirasinda da cizilir)
        self.board_sides = []           # yuzler
        self.board_top = self.board_bot = None
        self.T = B.T
        self._build()
        self.extent = (0.0, B.W, 0.0, B.H)
        if instrument:
            self._build_instrument()
            self.extent = (0.0, BB_X1, 0.0, B.H)

    # --- ilkel yapicilar ---
    def _vert(self, x, y, z):
        self.V.append((x, y, z))
        return len(self.V) - 1

    def box(self, g, cx, cy, rot, lx, ly, sx, sy, z0, z1, color, role=None, order=0, only=None, tag=None):
        """Parca merkezi (cx, cy) + yerel ofset (lx, ly), yerel boyut sx*sy, z0..z1, rot derece."""
        c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
        pts = []
        for ux, uy in ((-sx / 2, -sy / 2), (sx / 2, -sy / 2), (sx / 2, sy / 2), (-sx / 2, sy / 2)):
            x, y = lx + ux, ly + uy
            pts.append((cx + x * c - y * s, cy + x * s + y * c))
        base = len(self.V)
        for z in (z0, z1):
            for x, y in pts:
                self.V.append((x, y, z))
        ax, ay = c, s            # yerel +x yonu
        bx, by = -s, c           # yerel +y yonu
        quads = (((0, 3, 2, 1), (0, 0, -1)), ((4, 5, 6, 7), (0, 0, 1)),
                 ((0, 1, 5, 4), (-bx, -by, 0)), ((1, 2, 6, 5), (ax, ay, 0)),
                 ((2, 3, 7, 6), (bx, by, 0)), ((3, 0, 4, 7), (-ax, -ay, 0)))
        return self._add(g, base, quads, color, role, order, only, tag)

    def prism(self, g, cx, cy, r, z0, z1, n, color, role=None, order=0, only=None, tag=None, a0=0.0):
        base = len(self.V)
        ring = [(cx + r * math.cos(a0 + 2 * math.pi * k / n), cy + r * math.sin(a0 + 2 * math.pi * k / n))
                for k in range(n)]
        for z in (z0, z1):
            for x, y in ring:
                self.V.append((x, y, z))
        quads = [(tuple(range(n - 1, -1, -1)), (0, 0, -1)), (tuple(range(n, 2 * n)), (0, 0, 1))]
        for k in range(n):
            k2 = (k + 1) % n
            am = a0 + 2 * math.pi * (k + 0.5) / n
            quads.append(((k, k2, n + k2, n + k), (math.cos(am), math.sin(am), 0)))
        return self._add(g, base, quads, color, role, order, only, tag)

    def _add(self, g, base, quads, color, role, order, only, tag):
        faces = []
        for idx, n in quads:
            idx = tuple(base + i for i in idx)
            p = self.V[idx[0]]
            k = light_factor(n)
            faces.append((idx, n, n[0] * p[0] + n[1] * p[1] + n[2] * p[2], color, k, shade(color, k), role))
        xs = [self.V[i] for i in range(base, len(self.V))]
        ctr = tuple(sum(v[a] for v in xs) / len(xs) for a in range(3))
        for v in xs:
            for a in range(3):
                g.lo[a] = min(g.lo[a], v[a])
                g.hi[a] = max(g.hi[a], v[a])
        size = max(max(v[a] for v in xs) - min(v[a] for v in xs) for a in range(3))
        b = Box(faces, ctr, order, only, tag, detail=size < 0.6 and role is None)
        g.boxes.append(b)
        return b

    def group(self, name, side='T'):
        g = Group(name, side)
        self.groups.append(g)
        return g

    def decal(self, side, kind, flat, color, width=0.0, role=None, hq=False, z=None):
        if len(flat) < (6 if kind == 'poly' else 4):
            return
        if z is None:
            z = 0.004 if side == 'T' else -self.T - 0.004
        lvl = 'hq' if hq or (kind == 'line' and width < 0.2) else 'lq'
        V = self.VD[lvl]
        base = len(V)
        for i in range(0, len(flat), 2):
            V.append((flat[i], flat[i + 1], z))
        self.decals[side].append((kind, lvl, tuple(range(base, len(V))), color, width, role))

    def disc(self, side, x, y, r, color, role=None, n=16, hq=False, z=None):
        flat = []
        for k in range(n):
            a = 2 * math.pi * k / n
            flat += [x + r * math.cos(a), y + r * math.sin(a)]
        self.decal(side, 'poly', flat, color, role=role, hq=hq, z=z)

    # --- kart ---
    def _build_board(self):
        ol = B.OUTLINE
        area = sum(ol[i][0] * ol[(i + 1) % len(ol)][1] - ol[(i + 1) % len(ol)][0] * ol[i][1] for i in range(len(ol)))
        ccw = area > 0
        top = [self._vert(x, y, 0.0) for x, y in ol]
        bot = [self._vert(x, y, -self.T) for x, y in ol]
        n = len(ol)
        for i in range(n):
            j = (i + 1) % n
            dx, dy = ol[j][0] - ol[i][0], ol[j][1] - ol[i][1]
            nn = _norm((dy, -dx, 0) if ccw else (-dy, dx, 0))
            idx = (top[i], top[j], bot[j], bot[i])
            p = self.V[top[i]]
            k = light_factor(nn)
            self.board_sides.append((idx, nn, nn[0] * p[0] + nn[1] * p[1], PCB_EDGE, k, shade(PCB_EDGE, k), None))
        self.board_top = (top, shade(PCB, light_factor((0, 0, 1))))
        self.board_bot = (bot, shade(PCB, 0.55))
        self.shadow = [self._vert(x + 1.5, y - 2.0, -11.6) for x, y in ol]

    # --- parca kutuphanesi (yerel eksen: rot=0'da padler +-x yonunde) ---
    def _passive(self, g, ref, x, y, rot, L, W, H, kind):
        e = max(0.18, L * 0.2)
        ends = TIN
        body = {'R': '#1c1c1c', 'C': '#bfa070', 'L': '#3b3b3b'}.get(kind, '#bfa070')
        self.box(g, x, y, rot, -(L - e) / 2, 0, e, W, 0, H, ends)
        self.box(g, x, y, rot, (L - e) / 2, 0, e, W, 0, H, ends)
        self.box(g, x, y, rot, 0, 0, L - 2 * e, W * 0.98, 0, H * 0.98, body)

    def _tantalum(self, g, x, y, rot):
        self.box(g, x, y, rot, 0, 0, 2.4, 1.6, 0, 1.6, '#e8b51e')
        self.box(g, x, y, rot, -1.2, 0, 0.35, 1.2, 0, 0.9, TIN, order=-1)
        self.box(g, x, y, rot, 1.2, 0, 0.35, 1.2, 0, 0.9, TIN, order=-1)
        self.box(g, x, y, rot, -0.95, 0, 0.35, 1.6, 1.6, 1.62, '#9a6b0e', order=1)

    def _ic(self, g, x, y, rot, sx, sy, h, legs=(), color='#262626', dot=True):
        self.box(g, x, y, rot, 0, 0, sx, sy, 0.05, h, color)
        for lx, ly, lsx, lsy in legs:
            self.box(g, x, y, rot, lx, ly, lsx, lsy, 0, 0.18, TIN, order=-1)
        if dot and min(sx, sy) >= 1.9:
            self.box(g, x, y, rot, -sx / 2 + 0.6, sy / 2 - 0.6, 0.45, 0.45, h, h + 0.01, '#4a4a4a', order=1)

    def _led(self, g, ref, x, y, rot, rgb=False):
        if rgb:
            self.box(g, x, y, rot, 0, 0, 1.6, 1.5, 0, 0.25, '#efefea')
            self.box(g, x, y, rot, 0, 0, 1.25, 1.15, 0.25, 0.55, '#e8e8e8', role=('lens', ref), order=1, tag='h:' + ref)
        else:
            self.box(g, x, y, rot, 0, 0, 1.6, 0.8, 0, 0.35, '#efefea', tag='h:' + ref)
            self.box(g, x, y, rot, -0.68, 0, 0.24, 0.8, 0, 0.3, TIN, order=-1)
            self.box(g, x, y, rot, 0.68, 0, 0.24, 0.8, 0, 0.3, TIN, order=-1)
            self.box(g, x, y, rot, 0, 0, 1.15, 0.72, 0.35, 0.75, '#dddddd', role=('lens', ref), order=1, tag='h:' + ref)
        col = LEDS[ref][0]
        base = '#ffffff' if col == 'rgb' else LED_ON[col]
        self.disc('T', x, y, 3.6, add(PCB, base, 0.3), role=('spill', ref), n=18, z=0.008)
        self.disc('T', x, y, 1.9, add(PCB, base, 0.65), role=('spill', ref), n=14, z=0.009)

    def _male_header(self, g, x, y, rot, nx, ny, h, pin_col):
        p = 2.54
        self.box(g, x, y, rot, 0, 0, nx * p, ny * p, 0, 2.5, '#141414')
        for i in range(nx):
            for j in range(ny):
                lx, ly = (i - (nx - 1) / 2) * p, (j - (ny - 1) / 2) * p
                self.box(g, x, y, rot, lx, ly, 0.64, 0.64, 2.5, h, pin_col, order=1)

    def _shunt(self, g, x, y, rot, role=None, tag=None):
        self.box(g, x, y, rot, 0, 0, 5.0, 2.5, 2.5, 8.6, '#141416', role=role, order=2, tag=tag)
        self.box(g, x, y, rot, 0, 0, 3.4, 1.2, 8.6, 8.62, '#060606', order=3, tag=tag)

    def _stack_header(self, ref, x, y, pins):
        """BoosterPack: alt yuzde disi soket (SSQ), uste uzun kuyruklar = erkek pin."""
        n = len(pins)
        top = self.group(ref, 'T')
        for k, (num, sig) in enumerate(pins):
            py = y + ((n - 1) / 2 - k) * 2.54
            self.box(top, x, py, 0, 0, 0, 1.25, 1.25, 0, 0.35, '#d0d0d0')
            self.box(top, x, py, 0, 0, 0, 0.64, 0.64, 0.35, 6.0, GOLD, role=('pin', (ref, num)), order=1,
                     tag=f'h:pin:{ref}:{num}')
        bot = self.group(ref + '_bot', 'B')
        self.box(bot, x, y, 0, 0, 0, 2.54, 2.54 * n, -self.T - 8.5, -self.T, '#151515')
        for k in range(n):
            py = y + ((n - 1) / 2 - k) * 2.54
            self.box(bot, x, py, 0, 0, 0, 0.9, 0.9, -self.T - 8.55, -self.T - 8.5, '#000000', order=1)

    def _dip(self, x, y):
        """XU1 Mill-Max soket + MSP430G2553IN20 (pin 1 sol ust)."""
        g = self.group('XU1', 'T')
        self.box(g, x, y, 0, -3.81, 0, 2.3, 26.6, 0, 3.0, '#161616')
        self.box(g, x, y, 0, 3.81, 0, 2.3, 26.6, 0, 3.0, '#161616')
        self.box(g, x, y, 0, 0, 12.55, 5.3, 1.5, 0, 3.0, '#161616')
        self.box(g, x, y, 0, 0, -12.55, 5.3, 1.5, 0, 3.0, '#161616')
        for side in (-1, 1):
            for k in range(10):
                py = 11.43 - k * 2.54
                self.prism(g, x + side * 3.81, y + py, 0.75, 3.0, 3.03, 8, GOLD, order=1, a0=math.pi / 8)
        self.box(g, x, y, 0, 0, 0, 6.35, 26.0, 3.35, 6.6, '#1c1c1e', order=2, tag='h:XU1')
        for num in range(1, 21):
            side, k = (-1, num - 1) if num <= 10 else (1, 20 - num)
            py = 11.43 - k * 2.54
            role, tag = ('pin', ('XU1', num)), f'h:pin:XU1:{num}'
            self.box(g, x, y, 0, side * 3.6, py, 0.85, 1.5, 4.55, 4.85, TIN, role=role, order=3, tag=tag)
            self.box(g, x, y, 0, side * 3.86, py, 0.26, 0.5, 3.0, 4.85, TIN, role=role, order=3, tag=tag)
        self.box(g, x, y, 0, 0, 12.1, 1.6, 0.9, 6.6, 6.61, '#0c0c0c', order=4)        # centik
        self.prism(g, x - 2.0, y + 10.9, 0.45, 6.6, 6.61, 10, '#0c0c0c', order=4)    # pin-1 noktasi
        g.label = ((x, y, 6.62), (x, y - 1, 6.62), 'MSP430G2553IN20', 1.25)

    def _switch(self, ref, x, y, rot):
        """1188E yandan basmali tact switch; buton kart kenarina dogru (-x yerel)."""
        g = self.group(ref, 'T')
        t = 'h:' + ref
        self.box(g, x, y, rot, 0.0, 0, 3.0, 6.0, 0, 1.6, '#202020', tag=t)
        self.box(g, x, y, rot, 0.0, 0, 3.0, 6.0, 1.6, 3.5, '#bfc3c7', order=1, tag=t)
        for ly in (-2.0, 2.0):
            self.box(g, x, y, rot, 0.7, ly, 1.0, 1.0, 0, 0.2, TIN, order=-1)
        for pressed, dx in ((False, -2.05), (True, -1.6)):
            self.box(g, x, y, rot, dx, 0, 1.1, 2.2, 1.0, 2.6, '#2b2b2b', order=2, only=(ref, pressed), tag=t)

    def _usb(self, x, y):
        g = self.group('J102', 'T')
        self.box(g, x, y - 2.0, 0, 0, 0, 7.5, 5.4, 0, 2.6, '#c8ccd0', tag='h:J102')
        self.box(g, x, y + 0.72, 0, 0, 0, 6.6, 0.05, 0.45, 2.15, '#202020', order=1, tag='h:J102')

    def _build(self):
        self._build_board()
        P = {p[0]: p for p in B.PARTS}
        shunts = []
        skip = {'XU1', 'J1', 'J2', 'J3', 'J8', 'S1', 'S2', 'J102', 'J100', 'H1', 'H2'}
        for ref, fp, x, y, rot, side, h in B.PARTS:
            if ref in skip or ref.startswith('MH'):
                continue
            g = self.group(ref, 'T')
            kind = ref.rstrip('0123456789')
            if fp in ('0402', '0603', '0805_HV', '1206'):
                L, W, H = {'0402': (1.0, 0.5, 0.35), '0603': (1.6, 0.8, 0.45),
                           '0805_HV': (2.0, 1.25, 1.1), '1206': (3.2, 1.6, 0.55)}[fp]
                self._passive(g, ref, x, y, rot, L, W, H, kind)
            elif fp == '3216-18':
                self._tantalum(g, x, y, rot)
            elif fp.startswith('WL-SMCW') or fp == '19-337_RGB':
                self._led(g, ref, x, y, rot, rgb=fp == '19-337_RGB')
            elif fp == 'SOT-23':
                self._ic(g, x, y, rot, 2.9, 1.3, 1.0, legs=((-0.95, -0.9, 0.4, 0.6), (0.95, -0.9, 0.4, 0.6), (0, 0.9, 0.4, 0.6)))
            elif fp == 'SOT-323':
                self._ic(g, x, y, rot, 2.0, 1.25, 0.9, legs=((-0.65, -0.85, 0.3, 0.5), (0.65, -0.85, 0.3, 0.5), (0, 0.85, 0.3, 0.5)))
            elif fp == 'SOD-123':
                self._ic(g, x, y, rot, 2.7, 1.6, 1.1, legs=((-1.55, 0, 0.5, 0.6), (1.55, 0, 0.5, 0.6)), dot=False)
                self.box(g, x, y, rot, -0.95, 0, 0.35, 1.6, 1.1, 1.11, '#9a9a9a', order=1)
            elif fp == 'DCK0006A_N':
                self._ic(g, x, y, rot, 1.25, 2.0, 0.9, legs=tuple((sx * 0.9, sy * 0.65, 0.5, 0.25) for sx in (-1, 1) for sy in (-1, 0, 1)))
            elif fp == 'DRL0005A':
                self._ic(g, x, y, rot, 1.2, 1.6, 0.55)
            elif fp == 'DRV0006A':
                self._ic(g, x, y, rot, 2.0, 2.0, 0.75)
            elif fp == 'DPU0014A':
                self._ic(g, x, y, rot, 3.0, 2.0, 0.6)
            elif fp == 'RSA0016B':
                self._ic(g, x, y, rot, 4.0, 4.0, 0.9)
            elif fp == 'RGC0064B':
                self._ic(g, x, y, rot, 9.0, 9.0, 0.9, color='#2e2f31')
            elif fp == 'ECS_ECX_31B':
                self.box(g, x, y, rot, 0, 0, 3.2, 1.5, 0, 0.35, '#c9b48a')
                self.box(g, x, y, rot, 0, 0, 3.0, 1.3, 0.35, 0.9, '#d4d7da', order=1)
            elif fp == 'Murata_CSTCR':
                self.box(g, x, y, rot, 0, 0, 4.5, 2.0, 0, 1.1, '#d6c79f')
                for lx in (-1.9, 0, 1.9):
                    self.box(g, x, y, rot, lx, 0, 0.5, 2.1, 0, 0.25, TIN, order=-1)
            elif fp == 'CBC2518':
                self.box(g, x, y, rot, 0, 0, 2.5, 1.8, 0, 1.8, '#353535')
                for lx in (-1.15, 1.15):
                    self.box(g, x, y, rot, lx, 0, 0.3, 1.8, 0, 0.6, TIN, order=-1)
            elif fp.startswith('PEC03SAAN') or fp.startswith('TSW-102'):
                n = 3 if fp.startswith('PEC03') else 2
                self._male_header(g, x, y, rot, n, 1, h, TIN if fp.startswith('PEC') else GOLD)
            elif fp.startswith('PEC07DAAN'):
                self._male_header(g, x, y, rot, 7, 2, h, TIN)
            elif fp == 'SNT-100-BK-G':
                self.groups.remove(g)
                shunts.append((ref, x, y, rot))
                continue
            else:
                self.groups.remove(g)
        # J8 (RGB jumper'lari): basliktan degil, shunt konumlarindan yerlestirilir (2x3, 2.54 mm)
        sh = [P[f'SH-J8-{i}'] for i in (1, 2, 3)]
        jx, jy = sum(p[2] for p in sh) / 3, sum(p[3] for p in sh) / 3
        self._male_header(self.group('J8', 'T'), jx, jy, 0, 2, 3, 8.38, GOLD)
        byname = {g.name: g for g in self.groups}
        for ref, x, y, rot in shunts:
            role = tag = None
            if ref == 'SH-J101-4':
                role, tag = ('shunt', 'RXD'), 'h:RXD'
            elif ref == 'SH-J101-3':
                role, tag = ('shunt', 'TXD'), 'h:TXD'
            self._shunt(byname[ref.split('-')[1]], x, y, rot, role, tag)      # SH-J101-4 -> J101
        self._dip(P['XU1'][2], P['XU1'][3])
        self._stack_header('J1', P['J1'][2], P['J1'][3], sorted(J1_MAP.items()))
        self._stack_header('J2', P['J2'][2], P['J2'][3], sorted(J2_MAP.items(), reverse=True))
        self._stack_header('J3', P['J3'][2], P['J3'][3], sorted(J3_MAP.items()))
        for ref in ('S1', 'S2'):
            self._switch(ref, P[ref][2], P[ref][3], P[ref][4])
        self._usb(P['J102'][2], P['J102'][3])
        for ref in ('H1', 'H2'):
            g = self.group(ref, 'B')
            self.prism(g, P[ref][2], P[ref][3], 2.4, -self.T - 10.0, -self.T, 10, '#ecebe4')
        # yuzey detaylari: padler, delikler, silkscreen
        for flat in B.PADS_TOP:
            self.decal('T', 'poly', flat, GOLD, hq=True)
        for p in B.PARTS:
            if p[0].startswith('MH'):
                for side in 'TB':
                    self.disc(side, p[2], p[3], 2.15, '#8c8c86', n=20)
                    self.disc(side, p[2], p[3], 1.6, '#101010', n=20, z=(0.006 if side == 'T' else -self.T - 0.006))
        for flat in B.SILK_TOP_FILL:
            self.decal('T', 'poly', flat, SILK)
        for w, flat in B.SILK_TOP:                      # < 0.2 mm cizgiler yalnizca tam kalitede
            self.decal('T', 'line', flat, SILK, width=w)
        for flat in B.SILK_BOT_FILL:
            self.decal('B', 'poly', flat, SILK)
        for w, flat in B.SILK_BOT:
            self.decal('B', 'line', flat, SILK, width=w)


    # --- CENG 329 enstruman breadboard'u ---
    def _free(self, name):
        g = self.group(name, 'T')
        g.free = True
        return g

    def _build_instrument(self):
        z = BB_TOP
        g = self._free('BB')
        g.base = True
        cx, cy, w, h = (BB_X0 + BB_X1) / 2, (BB_Y0 + BB_Y1) / 2, BB_X1 - BB_X0, BB_Y1 - BB_Y0
        self.box(g, cx, cy, 0, 0, 0, w, h, TABLE_Z, z, '#efece2')
        self.box(g, cx, 44.0, 0, 0, 0, w - 4, 2.4, z - 0.6, z + 0.01, '#cfcabb', order=1)
        for y, col in ((6.0, '#d32f2f'), (8.5, '#1565c0'), (71.5, '#1565c0'), (74.0, '#d32f2f')):
            self.box(g, cx, y, 0, 0, 0, w - 6, 0.45, z, z + 0.02, col, order=1)
        g.label = ((cx, 68.5, z + 0.03), (cx + 1, 68.5, z + 0.03), 'CENG 329  sekiz tuslu enstruman', 2.6)
        for i, (ref, name, _) in enumerate(I.KEYS):
            self._tact(ref, KEY_X[i], KEY_Y, name)
            self._led5(f'L{i + 1}', KEY_X[i], LED_Y)
            self._resistor(f'R{i + 1}', KEY_X[i], RES_Y, ('#ff6f00', '#ff6f00', '#6d4c41'))   # 330 ohm
        for ref, (x, y) in FN_POS.items():
            self._tact(ref, x, y, ref)
        self._dip16(*IC_POS)
        self._led5('LS', *STAT_POS, label='MOD')
        self._resistor('R9', STAT_POS[0] + 7, STAT_POS[1], ('#ff6f00', '#ff6f00', '#6d4c41'))
        for wch, (x, y) in BUZ_POS.items():
            self._buzzer(wch, x, y)
            qx, qy = Q_POS[wch]
            self._to92(f'Q{1 if wch == "A" else 2}', qx, qy)
            self._resistor(f'R{10 if wch == "A" else 11}', qx - 7, qy, ('#6d4c41', '#212121', '#d32f2f'))  # 1k
        self._wires()

    def _tact(self, ref, x, y, label):
        """12 mm tact switch; kapak rengi basilinca koyulasir (rol 'key')."""
        z, t = BB_TOP, 'h:' + ref
        g = self._free(ref)
        self.box(g, x, y, 0, 0, 0, 12.0, 12.0, z, z + 3.4, '#2b2b2b', tag=t)
        self.box(g, x, y, 0, 0, 0, 12.0, 12.0, z + 3.4, z + 3.6, '#9ea3a8', order=1, tag=t)
        self.prism(g, x, y, 3.7, z + 3.6, z + 6.4, 14, KEY_CAP[ref], role=('key', ref), order=2, tag=t)
        g.label = ((x, y - 8.6, z + 0.03), (x + 1, y - 8.6, z + 0.03), label, 2.4)

    def _led5(self, ref, x, y, label=None):
        z, t = BB_TOP, 'h:' + ref
        g = self._free(ref)
        self.prism(g, x, y, 2.9, z + 0.5, z + 1.5, 14, '#dddddd', role=('lens', ref), tag=t)
        self.prism(g, x, y, 2.5, z + 1.5, z + 7.0, 14, '#dddddd', role=('lens', ref), order=1, tag=t)
        self.prism(g, x, y, 1.7, z + 7.0, z + 8.2, 10, '#dddddd', role=('lens', ref), order=2, tag=t)
        if label:
            g.label = ((x, y - 6.0, z + 0.03), (x + 1, y - 6.0, z + 0.03), label, 2.0)

    def _resistor(self, ref, x, y, bands):
        z = BB_TOP
        g = self._free(ref)
        self.box(g, x, y, 90, 0, 0, 6.3, 2.3, z + 0.4, z + 2.7, '#d8c49a', tag='h:' + ref)
        for k, col in enumerate(bands):
            self.box(g, x, y, 90, -1.8 + 1.1 * k, 0, 0.55, 2.4, z + 0.35, z + 2.75, col, order=1, tag='h:' + ref)
        for ly in (-4.2, 4.2):
            self.box(g, x, y, 90, ly, 0, 2.2, 0.5, z, z + 1.0, TIN, order=-1)

    def _dip16(self, x, y):
        z = BB_TOP
        g = self._free('U2')
        self.box(g, x, y, 0, 0, 0, 20.3, 6.4, z + 0.6, z + 3.9, '#1c1c1e', tag='h:U2')
        for j in range(8):
            for side in (-1, 1):
                self.box(g, x, y, 0, (j - 3.5) * 2.54, side * 3.7, 0.5, 1.4, z, z + 2.8, TIN, order=-1)
        self.prism(g, x - 10.0, y, 1.0, z + 3.9, z + 3.92, 10, '#0c0c0c', order=1)
        g.label = ((x, y, z + 3.95), (x + 1, y, z + 3.95), '74HC595', 1.7)

    def _buzzer(self, wch, x, y):
        z, t = BB_TOP, 'h:BZ' + wch
        g = self._free('BZ' + wch)
        self.prism(g, x, y, 6.0, z, z + 9.5, 22, '#1d1d1f', tag=t)
        self.prism(g, x, y, 5.6, z + 9.5, z + 9.6, 22, '#2a2a2d', role=('buzz', wch), order=1, tag=t)
        self.prism(g, x, y, 1.3, z + 9.6, z + 9.65, 10, '#050505', order=2, tag=t)
        g.label = ((x, y - 9.0, z + 0.03), (x + 1, y - 9.0, z + 0.03), f'buzzer {wch}', 2.2)

    def _to92(self, ref, x, y):
        z = BB_TOP
        g = self._free(ref)
        self.box(g, x, y, 0, 0, 0, 4.6, 3.6, z + 2.5, z + 7.0, '#1b1b1b', tag='h:' + ref)
        for lx in (-1.27, 0, 1.27):
            self.box(g, x, y, 0, lx, 0, 0.45, 0.45, z, z + 2.5, TIN, order=-1)
        g.label = ((x, y - 4.5, z + 0.03), (x + 1, y - 4.5, z + 0.03), ref, 1.8)

    def header_pins(self):
        """{('J1', 2): (x, y)} LaunchPad header pin konumlari (_stack_header ile ayni siralama)."""
        P = {p[0]: p for p in B.PARTS}
        out = {}
        for ref, mp, rev in (('J1', J1_MAP, False), ('J2', J2_MAP, True)):
            items = sorted(mp.items(), reverse=rev)
            n = len(items)
            for k, (num, _) in enumerate(items):
                out[(ref, num)] = (P[ref][2], P[ref][3] + ((n - 1) / 2 - k) * 2.54)
        return out

    def _wires(self):
        """Dupont jumper kablolari: header pininden yukari, havadan breadboard'a, asagi."""
        ix, iy = IC_POS
        targets = {f'KEY{i + 1}': (KEY_X[i] - 4.5, KEY_Y + 9.0) for i in range(8)}
        targets.update(SER=(ix - 3.5 * 2.54, iy - 6.5), SRCLK=(ix - 2.5 * 2.54, iy - 6.5),
                       RCLK=(ix - 1.5 * 2.54, iy - 6.5), STAT=(STAT_POS[0] - 4.0, STAT_POS[1] - 6.0),
                       BUZ_A=(Q_POS['A'][0] - 11.0, Q_POS['A'][1]), BUZ_B=(Q_POS['B'][0] - 11.0, Q_POS['B'][1]),
                       REC=(FN_POS['REC'][0] + 8.0, FN_POS['REC'][1] + 6.0),
                       PLAY=(FN_POS['PLAY'][0] + 8.0, FN_POS['PLAY'][1] + 6.0),
                       **{'3V3': (BB_X0 + 4.0, 74.0), 'GND': (BB_X0 + 7.0, 71.5)})
        pins = self.header_pins()
        th = 0.8
        for i, (sig, (pin, col)) in enumerate(I.WIRES.items()):
            (px, py), (tx, ty) = pins[pin], targets[sig]
            hw = 13.0 + 0.9 * i
            g = self._free('W:' + sig)
            tag = 'h:W:' + sig
            self.box(g, px, py, 0, 0, 0, th, th, 6.0, hw, col, tag=tag)
            L = math.hypot(tx - px, ty - py)
            ang = math.degrees(math.atan2(ty - py, tx - px))
            self.box(g, (px + tx) / 2, (py + ty) / 2, ang, 0, 0, L + th, th, hw - th, hw, col, tag=tag)
            self.box(g, tx, ty, 0, 0, 0, th, th, BB_TOP, hw, col, tag=tag)
            self.box(g, tx, ty, 0, 0, 0, 2.0, 2.0, BB_TOP, BB_TOP + 1.2, '#202020', order=1, tag=tag)


# ---------------------------------------------------------------- kamera
class Camera:
    def __init__(self):
        self.home = (B.W / 2, B.H / 2, 1.0)     # (hedef x, y, uzaklik carpani); enstrumanla genisler
        self.target = [B.W / 2, B.H / 2, 0.0]
        self.yaw, self.pitch, self.dist, self.fov = -22.0, 48.0, 175.0, 34.0
        self.w, self.h = 900, 700

    def fit(self, extent):
        x0, x1, y0, y1 = extent
        self.home = ((x0 + x1) / 2, (y0 + y1) / 2, max(1.0, (x1 - x0) / B.W * 0.6))

    def preset(self, name):
        hx, hy, k = self.home
        self.target = [hx, hy, 0.0]
        self.yaw, self.pitch, self.dist = {'3d': (-22.0, 48.0, 175.0), 'top': (0.0, 89.9, 155.0),
                                           'bottom': (0.0, -89.9, 155.0), 'front': (0.0, 12.0, 165.0)}[name]
        self.dist *= k

    def basis(self):
        yw, pt = math.radians(self.yaw), math.radians(self.pitch)
        fwd = (math.cos(pt) * math.sin(yw), math.cos(pt) * math.cos(yw), -math.sin(pt))
        cam = tuple(self.target[i] - fwd[i] * self.dist for i in range(3))
        r = _norm((fwd[1], -fwd[0], 0.0)) if abs(fwd[2]) < 0.99999 else (math.cos(yw), -math.sin(yw), 0.0)
        u = (r[1] * fwd[2] - r[2] * fwd[1], r[2] * fwd[0] - r[0] * fwd[2], r[0] * fwd[1] - r[1] * fwd[0])
        return cam, r, u, fwd

    def focal(self):
        return self.h / (2 * math.tan(math.radians(self.fov) / 2))

    def project(self, V):
        """-> (xs, ys, zs) ekran koordinatlari + derinlik; kameranin arkasi icin derinlik <= 0."""
        (cx, cy, cz), (rx, ry, rz), (ux, uy, uz), (fx, fy, fz) = self.basis()
        foc, w2, h2 = self.focal(), self.w / 2, self.h / 2
        xs, ys, zs = [], [], []
        ax, ay, az = xs.append, ys.append, zs.append
        for x, y, z in V:
            dx, dy, dz = x - cx, y - cy, z - cz
            d = dx * fx + dy * fy + dz * fz
            k = foc / d if d > 1.0 else foc
            ax(w2 + (dx * rx + dy * ry + dz * rz) * k)
            ay(h2 - (dx * ux + dy * uy + dz * uz) * k)
            az(d)
        return xs, ys, zs

    def pan(self, dx_px, dy_px):
        _, r, u, _ = self.basis()
        s = self.dist / self.focal()
        for i in range(3):
            self.target[i] += (-r[i] * dx_px + u[i] * dy_px) * s
        self.target[2] = max(-15.0, min(15.0, self.target[2]))


# ---------------------------------------------------------------- Tk penceresi
class Board3D:
    """Simulatore bagli 3D kart penceresi. app: gui.App (cpu, running, do_reset, do_run)."""

    def __init__(self, app):
        import tkinter as tk
        from tkinter import ttk
        self.app = app
        self.scene = Scene(instrument=getattr(app, 'instrument', None) is not None)
        self.cam = Camera()
        self.cam.fit(self.scene.extent)
        self.cam.preset('3d')
        self.win = w = tk.Toplevel(app)
        w.title('MSP-EXP430G2ET 3D')
        w.geometry('960x760')
        w.protocol('WM_DELETE_WINDOW', self.close)
        bar = ttk.Frame(w, padding=4)
        bar.pack(fill='x')
        for t, v in (('3D', '3d'), ('Ust', 'top'), ('Alt', 'bottom'), ('Yan', 'front')):
            ttk.Button(bar, text=t, width=5, command=lambda v=v: self.view(v)).pack(side='left', padx=2)
        self.show_levels = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text='Pin seviyeleri', variable=self.show_levels,
                        command=self._levels_toggled).pack(side='left', padx=10)
        self.legend = tk.Canvas(bar, height=18, width=330, highlightthickness=0, bg='#2b2f36')
        self.legend.pack(side='left')
        x = 4
        for key, txt in (('out1', 'cikis 1'), ('out0', 'cikis 0'), ('in1', 'giris 1'), ('in0', 'giris 0')):
            self.legend.create_rectangle(x, 4, x + 10, 14, fill=PIN_COL[key], outline='#555')
            self.legend.create_text(x + 14, 9, text=txt, anchor='w', fill='#e0e0e0', font=('TkDefaultFont', 10))
            x += 80
        self.cv = tk.Canvas(w, bg=BG, highlightthickness=0)
        self.cv.pack(fill='both', expand=True)
        self.info = tk.StringVar(value=self._help_text())
        ttk.Label(w, textvariable=self.info, anchor='w', relief='sunken').pack(fill='x', side='bottom')
        self.pressed = {'S1': False, 'S2': False}
        self._key_up_jobs = {}
        self.flash_until = {'TXD': 0.0, 'RXD': 0.0}
        self.dyn = {}
        self.state = {}
        self._drag = None
        self._pending = None
        self._hq_job = None
        self._flash_job = None
        self._hud = None
        self._last_interact = 0.0
        self._last_upd = self._hud_t = 0.0
        self._upd_job = None
        self._pool = None               # kalici yuzey detayi ogeleri (silkscreen, pad, LED isigi)
        self._aqua = w.tk.call('tk', 'windowingsystem') == 'aqua'
        self._aa = None
        self._above = True
        c = self.cv
        c.bind('<Configure>', self._resize)
        c.bind('<ButtonPress-1>', self._b1_down)
        c.bind('<B1-Motion>', self._b1_move)
        c.bind('<ButtonRelease-1>', self._b1_up)
        for b in ('2', '3'):
            c.bind(f'<ButtonPress-{b}>', lambda e: self._start(e, 'pan'))
            c.bind(f'<B{b}-Motion>', self._move)
            c.bind(f'<ButtonRelease-{b}>', self._end)
        c.bind('<MouseWheel>', lambda e: self._zoom(1 if e.delta > 0 else -1))
        c.bind('<Button-4>', lambda e: self._zoom(1))
        c.bind('<Button-5>', lambda e: self._zoom(-1))
        c.bind('<Motion>', self._hover)
        w.bind('<KeyPress>', self._key_down)
        w.bind('<KeyRelease>', self._key_up)

    def _help_text(self):
        s = ('Sol tik + surukle: dondur   Sag tik / Shift + surukle: kaydir   Tekerlek: yakinlas   '
             'S1 (P1.3) ve S2 (RESET) tiklanabilir')
        if self.scene.instrument:
            s = ('Enstruman: tuslara tikla veya klavye A S D F G H J K = Do..Do\', R = REC, P = PLAY '
                 '(PLAY 1 s basili = oyun)   Sol tik + surukle: dondur   Tekerlek: yakinlas   0: gorunumu sifirla')
        return s

    def set_instrument(self, on):
        """Breadboard'u sahneye ekle/kaldir (sahne yeniden kurulur)."""
        if self.scene.instrument == bool(on):
            return
        self.scene = Scene(instrument=bool(on))
        self.cam.fit(self.scene.extent)
        self.cam.preset('3d')
        self.cv.delete('all')
        self._pool = None
        self._hud = None
        self.state = {}
        self.info.set(self._help_text())
        self.redraw()

    # --- klavye: tus basili tutulunca macOS/X11 otomatik tekrar gonderir; birakma 40 ms geciktirilir
    def _key_down(self, e):
        k = (e.keysym or '').lower()
        ref = KEYBOARD.get(k) if self.scene.instrument else None
        if ref:
            job = self._key_up_jobs.pop(ref, None)
            if job:
                self.win.after_cancel(job)
            self._inst_press(ref)
            return 'break'
        if k in ('r', '0') and not ref:
            self.view('3d')

    def _key_up(self, e):
        ref = KEYBOARD.get((e.keysym or '').lower()) if self.scene.instrument else None
        if ref:
            old = self._key_up_jobs.pop(ref, None)
            if old:
                self.win.after_cancel(old)
            self._key_up_jobs[ref] = self.win.after(40, lambda: self._inst_release(ref))
            return 'break'

    def _inst_press(self, ref):
        inst = getattr(self.app, 'instrument', None)
        if inst is None or ref in inst.held:
            return
        inst.press(ref)
        self.update_state(force=True)

    def _inst_release(self, ref):
        self._key_up_jobs.pop(ref, None)
        inst = getattr(self.app, 'instrument', None)
        if inst is not None and ref in inst.held:
            inst.release(ref)
            self.update_state(force=True)

    # --- dis API ---
    def alive(self):
        try:
            return bool(self.win.winfo_exists())
        except Exception:
            return False

    def interacting(self):
        """Kullanici su an dondurup/kaydirip/yakinlastiriyor mu (simulator tick payini kucultur)."""
        return time.perf_counter() - self._last_interact < 0.25

    def lift(self):
        self.win.deiconify()
        self.win.lift()
        self.win.focus_set()

    def close(self):
        if self._aqua:
            self.win.tk.call('set', 'tk::mac::CGAntialiasLimit', 0)
        if self.pressed['S1']:
            self.app.cpu.p1.set_input(3, 1)
        inst = getattr(self.app, 'instrument', None)
        if inst is not None:
            for ref in list(inst.held):
                inst.release(ref)
        self.win.destroy()
        if getattr(self.app, 'board3d', None) is self:
            self.app.board3d = None

    def flash(self, kind):
        self.flash_until[kind] = time.perf_counter() + 0.12
        self.update_state()
        if self._flash_job is None:
            self._flash_job = self.win.after(140, self._flash_end)

    def _flash_end(self):
        self._flash_job = None
        self.update_state()
        if any(t > time.perf_counter() for t in self.flash_until.values()):
            self._flash_job = self.win.after(60, self._flash_end)

    def view(self, name):
        self.cam.preset(name)
        self.redraw()

    # --- durum -> renkler ---
    def _compute_state(self):
        cpu = self.app.cpu
        pins = pin_states(cpu)
        st = {}
        lv = led_levels(pins)
        st[('lens', 'D1')] = lv['D1']
        st[('lens', 'D2')] = lv['D2']
        st[('lens', 'D3')] = lv['D3']
        st[('lens', 'D100')] = 1.0 if self.app.running else 0.0
        st[('lens', 'D101')] = 1.0
        st[('lens', 'D102')] = 1.0
        for ref in LEDS:
            st[('spill', ref)] = st[('lens', ref)]
        show = self.show_levels.get()
        for g, mp in (('J1', J1_MAP), ('J2', J2_MAP), ('XU1', DIP_MAP)):
            for num, sig in mp.items():
                st[('pin', (g, num))] = pin_class(pins[sig]) if show and isinstance(sig, tuple) else None
        now = time.perf_counter()
        for k in ('TXD', 'RXD'):
            st[('shunt', k)] = self.flash_until[k] > now
        inst = getattr(self.app, 'instrument', None)
        if self.scene.instrument:
            for i in range(8):
                st[('lens', f'L{i + 1}')] = 1.0 if inst and inst.leds >> i & 1 else 0.0
            st[('lens', 'LS')] = 1.0 if inst and inst.status_led else 0.0
            for wch in 'AB':
                st[('buzz', wch)] = bool(inst and inst.buzzer(wch))
            for ref in INST_KEYS:
                st[('key', ref)] = bool(inst and ref in inst.held)
        self._pins = pins
        return st

    def _role_fill(self, role, val):
        """(renk veya None=varsayilan, gorunur mu)"""
        kind, key = role
        if kind == 'key':
            return (shade(KEY_CAP[key], 0.5) if val else None), True
        if kind == 'buzz':
            return (BUZ_GLOW if val else None), True
        if kind == 'lens' or kind == 'spill':
            col = (LEDS.get(key) or INST_LEDS[key])[0]
            if col == 'rgb':
                r, g, b = val
                lit = r or g or b
                on = _hex(255 * r, 255 * g + 40 * (r and not g), 255 * b) if lit else None
                if kind == 'lens':
                    return (mix('#ffffff', on, 0.85) if lit else '#e6e6e6'), True
                return on, bool(lit)
            if kind == 'lens':
                return (mix(LED_OFF[col], LED_ON[col], val) if val else LED_OFF[col]), True
            return LED_ON[col], val > 0
        if kind == 'pin':
            return (PIN_COL[val] if val else None), True
        if kind == 'shunt':
            return (FLASH[key] if val else None), True
        return None, True

    def update_state(self, force=False):
        """Simulator durumunu modele yansit. macOS'ta pencerede herhangi bir degisiklik tum pencereyi yeniden
        cizdirir (~25-35 ms), bu yuzden en fazla UPDATE_HZ kez/sn; HUD metni ayrica en fazla 2 kez/sn."""
        if not self.alive():
            return
        now = time.perf_counter()
        wait = 1.0 / UPDATE_HZ - (now - self._last_upd)
        if not force and wait > 0:
            if self._upd_job is None:
                self._upd_job = self.win.after(int(wait * 1000) + 1, self._deferred_update)
            return
        self._last_upd = now
        st = self._compute_state()
        changed = False
        for role, val in st.items():
            if self.state.get(role, object()) == val:
                continue
            changed = True
            self.state[role] = val
            for item, base, k, kind in self.dyn.get(role, ()):
                col, vis = self._role_fill(role, val)
                if kind == 'face':
                    f = shade(col, k) if col else shade(base, k)
                    self.cv.itemconfigure(item, fill=f, outline=f)
                else:                                     # spill decal
                    if vis and col and self._above:
                        self.cv.itemconfigure(item, state='normal', fill=add(PCB, col, base))
                    else:
                        self.cv.itemconfigure(item, state='hidden')
        if changed or force or now - self._hud_t > 0.5:
            self._update_hud()

    def _deferred_update(self):
        self._upd_job = None
        self.update_state()

    def _update_hud(self):
        if not self._hud:
            return
        cpu, app = self.app.cpu, self.app
        if app.running:
            mode = 'LPM (uyku)' if cpu.r[2] & 0x10 else 'Calisiyor'
            hz = getattr(app, 'sim_hz', None)
            if hz:
                mode += f' {hz / 1e6:.2f} MHz'
        else:
            mode = {'halt': 'Durdu (jmp $)', 'break': 'Breakpoint', 'sleep': 'Uyuyor'}.get(cpu.stop, 'Duraklatildi')
        txt = f'{mode}   PC={cpu.r[0]:04X}   {cpu.cycles} cycle'
        inst = getattr(app, 'instrument', None)
        if inst is not None and self.scene.instrument:
            audio = getattr(app, 'audio', None)
            txt += f'\n{inst.describe()}   ses: {audio.backend if audio else "-"}'
        self._hud_t = time.perf_counter()
        if self.cv.itemcget(self._hud, 'text') != txt:
            self.cv.itemconfigure(self._hud, text=txt)

    def _levels_toggled(self):
        self.update_state(force=True)

    # --- cizim ---
    def _resize(self, e):
        self.cam.w, self.cam.h = max(e.width, 50), max(e.height, 50)
        self.redraw()

    def redraw(self, hq=True):
        if self._pending:
            self.win.after_cancel(self._pending)
            self._pending = None
        self.render(hq)

    def request(self, hq=False):
        if self._pending is None:
            self._pending = self.win.after_idle(self._do_pending, hq)

    def _do_pending(self, hq):
        self._pending = None
        self.render(hq)

    def _ensure_pool(self):
        """Yuzey detaylari (silkscreen, pad, delik, LED isigi) sabit: ogeleri bir kez olustur, sonra coords()."""
        if self._pool is not None:
            return
        cv = self.cv
        self._pool, self._spill = [], {}
        for side in ('T', 'B'):
            for kind, lvl, idx, color, width, role in self.scene.decals[side]:
                tags = ('decal',) if role else ('decal', 'd' + side, 'd' + lvl)
                if kind == 'line':
                    it = cv.create_line(0, 0, 1, 1, fill=color, width=1, capstyle='round', joinstyle='round',
                                        tags=tags, state='hidden')
                else:
                    it = cv.create_polygon(0, 0, 1, 0, 1, 1, fill=color, outline='', tags=tags, state='hidden')
                self._pool.append((it, side, lvl, kind, idx, width, role))
                if role:
                    self._spill.setdefault(role, []).append((it, 0.3 if len(idx) >= 18 else 0.65, 1.0, 'spill'))
        self._pool_mode = self._pool_scale = None

    def render(self, hq=True):
        """hq=False: surukleme/yakinlastirma karesi (kucuk yuzler, ince cizgiler, padler ve kenar cizgileri yok)."""
        sc, cam, cv = self.scene, self.cam, self.cv
        t0 = time.perf_counter()
        if self._aqua and self._aa != hq:
            # macOS: surukleme karelerinde kenar yumusatmayi kapat (cizim ~%40 hizlanir); tam karede geri ac
            cv.tk.call('set', 'tk::mac::CGAntialiasLimit', 0 if hq else 100)
            self._aa = hq
        self._ensure_pool()
        cv.delete('dyn')
        self.dyn = {k: list(v) for k, v in self._spill.items()}
        self.state = self._compute_state()
        C, r, u, f = cam.basis()
        xs, ys, zs = cam.project(sc.V)
        scale = cam.focal() / cam.dist
        above = self._above = C[2] > -sc.T / 2
        side = 'T' if above else 'B'
        min_area = 0.75 if hq else 3.0
        create = cv.create_polygon
        tcall, cw = cv.tk.call, cv._w            # tkinter'in secenek isleme yukunu atla (sik cagri)
        cx, cy, cz = C

        def visible(faces):
            out = []
            for face in faces:
                n = face[1]
                if n[0] * cx + n[1] * cy + n[2] * cz - face[2] <= 1e-6:
                    continue
                if min(zs[i] for i in face[0]) <= 1.0:
                    continue
                out.append(face)
            return out

        def draw_face(face, tags):
            idx, _, _, base, k, fill, role = face
            coords = []
            px, py = xs[idx[-1]], ys[idx[-1]]
            a = 0.0
            for i in idx:
                x, y = xs[i], ys[i]
                a += px * y - x * py
                px, py = x, y
                coords.append(x)
                coords.append(y)
            a = abs(a) * 0.5
            if a < min_area:
                return
            if role:
                col, _ = self._role_fill(role, self.state.get(role))
                if col:
                    fill = shade(col, k)
            it = tcall(cw, 'create', 'polygon', *coords, '-fill', fill,
                       '-outline', fill if hq and a >= OUTLINE_MIN_PX2 else '', '-tags', tags)
            if role:
                self.dyn.setdefault(role, []).append((it, base, k, 'face'))

        def dist2(lo, hi):
            dx = max(lo[0] - cx, 0.0, cx - hi[0])
            dy = max(lo[1] - cy, 0.0, cy - hi[1])
            dz = max(lo[2] - cz, 0.0, cz - hi[2])
            return dx * dx + dy * dy + dz * dz

        board_d = dist2((0.0, 0.0, -sc.T), (B.W, B.H, 0.0))

        def draw_groups(gside):
            """gside tarafindaki kart parcalari + kartin disindaki (free) gruplar: kameraya kartin kendisinden
            uzaksa kart cizilmeden once, yakinsa sonra. Breadboard govdesi (base) kendi parcalarindan once."""
            gs = []
            for g in sc.groups:
                d = dist2(g.lo, g.hi)
                if g.free:
                    if (d > board_d) != (gside == pre):
                        continue
                elif g.side != gside:
                    continue
                gs.append((d, g))
            gs.sort(key=lambda t: (not t[1].base, -t[0]))
            fx, fy, fz = f
            for _, g in gs:
                flip = (g.side == 'B') == above
                boxes = [bx for bx in g.boxes if (hq or not bx.detail)
                         and (bx.only is None or self.pressed.get(bx.only[0]) == bx.only[1])]
                if flip:
                    boxes.sort(key=lambda bx: (-bx.order, -((bx.center[0] - cx) * fx + (bx.center[1] - cy) * fy + (bx.center[2] - cz) * fz)))
                else:
                    boxes.sort(key=lambda bx: (bx.order, -((bx.center[0] - cx) * fx + (bx.center[1] - cy) * fy + (bx.center[2] - cz) * fz)))
                for bx in boxes:
                    tags = (bx.tag, 'dyn') if bx.tag else ('dyn',)
                    for face in visible(bx.faces):
                        draw_face(face, tags)
                if g.label and g.side == 'T' and above:
                    self._draw_label(g.label, cam)

        def draw_board():
            sides = visible(sc.board_sides)
            sides.sort(key=lambda fc: -sum(zs[i] for i in fc[0]))
            for face in sides:
                draw_face(face, ('dyn',))
            idx, fill = sc.board_top if above else sc.board_bot
            create([v for i in idx for v in (xs[i], ys[i])], fill=fill, outline=fill if hq else '', tags=('dyn',))

        def place_decals():
            proj = {'lq': cam.project(sc.VD['lq'])}
            if hq:
                proj['hq'] = cam.project(sc.VD['hq'])
            mode = (side, hq)
            if mode != self._pool_mode:
                cv.itemconfigure('decal', state='hidden')
                cv.itemconfigure('d' + side, state='normal')
                if not hq:
                    cv.itemconfigure('dhq', state='hidden')
                self._pool_mode = mode
            rescale = scale != self._pool_scale
            self._pool_scale = scale
            coords, cfg = cv.coords, cv.itemconfigure
            for it, s_, lvl, kind, idx, width, role in self._pool:
                if s_ != side or (lvl == 'hq' and not hq):
                    continue
                X, Y, _ = proj[lvl]
                coords(it, [v for i in idx for v in (X[i], Y[i])])
                if kind == 'line' and rescale:
                    lw = max(1.0, width * scale)
                    rnd = 'round' if lw >= 2.5 else 'butt'       # ince cizgide yuvarlak uc gorunmez ama pahali
                    cfg(it, width=lw, capstyle=rnd, joinstyle='round' if lw >= 2.5 else 'miter')
                if role:
                    col, vis = self._role_fill(role, self.state.get(role))
                    t = 0.3 if len(idx) >= 18 else 0.65
                    if vis and col:
                        cfg(it, state='normal', fill=add(PCB, col, t))
                    else:
                        cfg(it, state='hidden')
            cv.tag_raise('decal')                 # alt katmanlarin (kart, alt parcalar) ustune

        if above and cz > -11.6:                  # zemindeki golge
            create([v for i in sc.shadow for v in (xs[i], ys[i])], fill=SHADOW, outline='', tags=('dyn',))
        pre, post = ('B', 'T') if above else ('T', 'B')
        draw_groups(pre)
        draw_board()
        place_decals()
        draw_groups(post)
        self._hud = cv.create_text(12, 12, anchor='nw', fill='#e8e8e8', font=('TkFixedFont', 12), text='',
                                   tags=('dyn',))
        cv.create_text(12, cam.h - 10, anchor='sw', fill='#8a9099', font=('TkDefaultFont', 10), tags=('dyn',),
                       text='MSP-EXP430G2ET  (58.4 x 78.7 mm, TI tasarim dosyalarindan)')
        self._update_hud()
        self.last_ms = (time.perf_counter() - t0) * 1000
        if not hq:
            if self._hq_job:
                self.win.after_cancel(self._hq_job)
            self._hq_job = self.win.after(180, self._hq_render)

    def _hq_render(self):
        self._hq_job = None
        if self._drag is None:
            self.render(True)

    def _draw_label(self, label, cam):
        (p0, p1, text, size) = label
        sx, sy, sz = cam.project([p0, p1])
        if min(sz) <= 1.0:
            return
        px = size * cam.focal() / sz[0]
        if px < 6:
            return
        # yazi yonu: cipin uzun ekseni boyunca, centik solda olacak sekilde (pin 1 -> asagi)
        ang = math.degrees(math.atan2(-(sy[1] - sy[0]), sx[1] - sx[0]))
        self.cv.create_text(sx[0], sy[0], text=text, angle=ang, fill='#b8b8b8',
                            font=('Helvetica', -int(px), 'bold'), tags=('dyn',))

    # --- fare ---
    def _tag_under(self):
        for it in self.cv.find_withtag('current'):
            for t in self.cv.gettags(it):
                if t.startswith('h:'):
                    return t[2:]
        return None

    def _b1_down(self, e):
        t = self._tag_under()
        if t in INST_KEYS and self.scene.instrument:
            self._drag = ('ikey', t)
            self._inst_press(t)
            return
        if t in ('S1', 'S2'):
            self.pressed[t] = True
            if t == 'S1':
                self.app.cpu.p1.set_input(3, 0)         # S1: P1.3'u GND'ye ceker
            self._drag = ('button', t)
            self.redraw()
            self.app.refresh()
            return
        self._start(e, 'pan' if e.state & 1 else 'rot')

    def _b1_move(self, e):
        if self._drag and self._drag[0] not in ('button', 'ikey'):
            self._move(e)

    def _b1_up(self, e):
        if self._drag and self._drag[0] == 'ikey':
            self._inst_release(self._drag[1])
            self._drag = None
            return
        if self._drag and self._drag[0] == 'button':
            t = self._drag[1]
            self.pressed[t] = False
            self._drag = None
            if t == 'S1':
                self.app.cpu.p1.set_input(3, 1)
                self.app.refresh()
            else:
                self._reset_pressed()
            self.redraw()
            return
        self._end(e)

    def _reset_pressed(self):
        app = self.app
        was = app.running
        app.do_reset()
        if was:
            app.do_run()

    def _start(self, e, mode):
        self._drag = (mode, e.x, e.y)

    def _move(self, e):
        if not self._drag or self._drag[0] in ('button', 'ikey'):
            return
        mode, x0, y0 = self._drag
        dx, dy = e.x - x0, e.y - y0
        self._drag = (mode, e.x, e.y)
        self._last_interact = time.perf_counter()
        if mode == 'rot':
            self.cam.yaw = (self.cam.yaw + dx * 0.45) % 360
            self.cam.pitch = max(-89.9, min(89.9, self.cam.pitch + dy * 0.35))
        else:
            self.cam.pan(dx, dy)
        self.request(hq=False)

    def _end(self, e):
        self._drag = None
        if self._hq_job is None:
            self.redraw()

    def _zoom(self, d):
        self._last_interact = time.perf_counter()
        self.cam.dist = max(25.0, min(600.0, self.cam.dist * (0.88 if d > 0 else 1 / 0.88)))
        self.request(hq=False)

    def _hover(self, e):
        t = self._tag_under()
        if not t:
            return
        pins = getattr(self, '_pins', None) or pin_states(self.app.cpu)
        if t.startswith('pin:'):
            _, g, num = t.split(':')
            num = int(num)
            sig = {'J1': J1_MAP, 'J2': J2_MAP, 'J3': J3_MAP, 'XU1': DIP_MAP}[g][num]
            where = f'{g}.{num}' if g != 'XU1' else f'XU1 pin {num}'
            if isinstance(sig, tuple):
                lvl, out = pins[sig]
                s = f'{where}   {sig_name(sig)}   {"cikis" if out else "giris"} = {lvl}'
            else:
                s = f'{where}   {sig}'
        elif t in INST_LEDS:
            s = INST_LEDS[t][2]
        elif t in INST_KEYS:
            names = dict((k, (n, b)) for k, n, b in I.KEYS)
            if t in names:
                n, b = names[t]
                s = f'{t}: {n} tusu, P1.{b} (GND\'ye basar)   klavye: {"asdfghjk"[b].upper()}'
            else:
                s = f'{t} tusu, P2.{4 if t == "REC" else 5}   klavye: {t[0]}'
        elif t.startswith('W:'):
            sig = t[2:]
            (hdr, num), _ = I.WIRES[sig]
            mp = {'J1': J1_MAP, 'J2': J2_MAP}[hdr]
            s = f'Kablo {sig}: {hdr}.{num} ({sig_name(mp[num])}) -> breadboard'
        elif t in ('U2', 'BZA', 'BZB', 'Q1', 'Q2') or t[:1] == 'R' and t[1:].isdigit():
            inst = getattr(self.app, 'instrument', None)
            s = {'U2': '74HC595: SER=P2.0 SRCLK=P2.2 RCLK=P2.3, Q0-Q7 -> LED1-LED8',
                 'BZA': 'Buzzer A: P2.1 = TA1.1 -> Q1 (NPN)', 'BZB': 'Buzzer B: P2.6 = TA0.1 -> Q2 (NPN)',
                 'Q1': 'Q1 2N2222: buzzer A surucusu', 'Q2': 'Q2 2N2222: buzzer B surucusu'}.get(
                t, f'{t}: ' + ('1 kohm baz direnci' if t in ('R10', 'R11') else '330 ohm LED direnci'))
            if inst is not None and t in ('BZA', 'BZB'):
                hz = inst.buzzer(t[2])
                s += f'   {I.note_name(hz)[0]} {hz:.1f} Hz' if hz else '   sessiz'
        elif t in LEDS:
            col, src, jmp = LEDS[t]
            ad = {'green': 'yesil', 'red': 'kirmizi', 'yellow': 'sari', 'rgb': 'RGB'}[col]
            if isinstance(src, tuple) and isinstance(src[0], tuple):
                s = f'{t} {ad} LED  ({jmp}: R=P2.1  G=P2.3  B=P2.5)'
            elif src:
                s = f'{t} {ad} LED  ({sig_name(src)}, jumper {jmp})'
            else:
                s = f'{t} {ad} LED  ({jmp})'
        else:
            s = {'S1': 'S1: P1.3 kullanici butonu (basili tut = 0)', 'S2': 'S2: RESET butonu',
                 'XU1': 'XU1: MSP430G2553IN20 (DIP-20 soket)', 'J102': 'J102: micro-USB (eZ-FET)',
                 'TXD': 'J101 TXD>> : hedef UART cikisi (UCA0TXD, P1.2)',
                 'RXD': 'J101 RXD<< : hedef UART girisi (UCA0RXD, P1.1)'}.get(t, t)
        self.info.set(s)
