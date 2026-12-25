"""Breadboard build of the instrument: which lead goes into which hole.

The 3D view draws exactly this data. check() follows the real connections (breadboard strips, split
power rails, jumper wires, switch contacts) and compares them with the circuit that instrument.py
simulates, so the picture, the simulation and the firmware cannot disagree.

Board 1 holds the 8 keys with their LEDs, board 2 the mode LEDs, the 3 buttons and the two buzzers.
All buttons are the small 6 x 6 mm type with two legs, 5 mm apart: one empty hole between the legs. They
cannot reach across the gap in the middle of a board, so a short wire brings each line to the lower half.
guide() splits the same data into the steps of the Build tab.
Power rails:  top red = LEDCOM,  bottom red = KEYCOM,  top blue of board 2 = GND.

Hole names: 'BB1:j17' = breadboard 1, row j, column 17.  Rails: 'BB1:T+18' = top red rail next to
column 18, 'T-' top blue, 'B+' bottom red, 'B-' bottom blue.  Header pins: 'LP1:J1.8'.
"""
from . import board_g2et as G
from .board3d import J1_MAP, J2_MAP, Scene, sig_name
from .instrument import BUZZER_OHMS, BUZZERS, GAME, KEY_OHMS, KEYCOM, LED_OHMS, LEDCOM, MODES, NOTES

NAMES = ('Do', 'Re', 'Mi', 'Fa', 'Sol', 'La', 'Si', 'Do')
NOTE_COLORS = ['#8d5a3b', '#d93a32', '#ef8a1d', '#f2cf2b', '#3fa650', '#2f77d0', '#8d55b8', '#8c9296']
WHITE, PINK, BLACK, GREY, TEAL = '#f4f2ea', '#e58fb0', '#22282b', '#a9b1b4', '#35b6a6'
PITCH = 2.54
ROWS = {r: -13.97 + i * PITCH if i < 5 else 3.81 + (i - 5) * PITCH for i, r in enumerate('abcdefghij')}
RAILS = {'T+': 24.14, 'T-': 21.6, 'B+': -21.6, 'B-': -24.14}
RAIL_COLS = [c for c in range(3, 62) if (c - 3) % 6 != 5]      # groups of five holes
BB_X = {'BB1': -83.0, 'BB2': 83.0}                             # centre of each breadboard (y = 0)
LP_POS = {'LP1': (-G.W / 2, 62.0)}                             # lower left corner of the LaunchPad
KEY_COL = 11                                                   # left leg of the first key on board 1
MODE_COL = {'FREE': 5, 'REC': 11, 'PLAY': 17}                  # the same on board 2
GAME_COL, BUZZER_COL = 23, (37, 49)
BUTTON_SPAN = 2                                                # columns between the two legs of a button

PAGE = dict(
    lp=LP_POS, lpNames={'LP1': 'MCU'}, s1={'LP1': 'game'},     # S1 on the LaunchPad is the same pin as GAME
    removed={'LP1': ['J6', 'J7', 'J8', 'RXD', 'TXD']},         # shunts: LEDs on P1.0, P1.6, RGB LED, USB serial port
    railNames={'BB1': {'T+': 'LEDCOM', 'T-': 'not used', 'B+': 'KEYCOM', 'B-': 'not used'},
               'BB2': {'T+': 'LEDCOM', 'T-': 'GND', 'B+': 'KEYCOM', 'B-': 'not used'}},
    captions={'BB1': '8 keys and 8 LEDs', 'BB2': 'Modes, controls and two buzzers'},
    jumpers='Take these jumpers off the LaunchPad: J6, J7, J8, RXD and TXD.')

PIN_OF = {sig_name(s): f'{j}.{n}' for j, m in (('J1', J1_MAP), ('J2', J2_MAP)) for n, s in m.items()}
SIGNAL = {v: k for k, v in PIN_OF.items()}


def _pin(lp, p):
    return f'{lp}:{PIN_OF[p if isinstance(p, str) else f"{p[0].upper()}.{p[1]}"]}'


def build():
    """(parts, wires). Part: id, type, holes, ... Wire: id, a, b, color, name, via."""
    parts, wires = [], []

    def part(id_, type_, holes, **kw):
        parts.append(dict(id=id_, type=type_, holes=holes, **kw))

    def wire(a, b, color, name, via=None):
        wires.append(dict(id=f'W{len(wires) + 1}', a=a, b=b, color=color, name=name, via=via))

    pin = lambda p: _pin('LP1', p)

    def led(name, bb, c, **kw):
        part(f'LED_{name}', 'led', [f'{bb}:h{c}', f'{bb}:h{c + 1}'], **kw)
        part(f'RL_{name}', 'resistor', [f'{bb}:j{c + 1}', f'{bb}:T+{c + 1}'], ohms=LED_OHMS)

    def contact(name, type_, bb, c, **kw):
        part(name, type_, [f'{bb}:c{c}', f'{bb}:c{c + BUTTON_SPAN}'], **kw)

    for k in range(8):
        c = KEY_COL + 6 * k
        contact(f'KEY{k}', 'key', 'BB1', c, key=k, label=NAMES[k], color=NOTE_COLORS[k])
        led(k, 'BB1', c, led=k, color='green')
        part(f'RK_{k}', 'resistor', [f'BB1:a{c + 2}', f'BB1:B+{c + 2}'], ohms=KEY_OHMS)
        wire(pin(NOTES[k]), f'BB1:j{c}', NOTE_COLORS[k], f'note line {NAMES[k]}')
        wire(f'BB1:f{c}', f'BB1:e{c}', NOTE_COLORS[k], f'link over the gap, {NAMES[k]}')

    for i, (name, led_color, color) in enumerate((('FREE', 'green', None), ('REC', 'red', '#d93a32'), ('PLAY', 'yellow', '#e8b820'))):
        c = MODE_COL[name]
        led(name, 'BB2', c, led=8 + i, color=led_color, label=name)
        wire(pin(MODES[name]), f'BB2:j{c}', PINK if color else WHITE, f'{name} line')
        if color:
            wire(f'BB2:f{c}', f'BB2:e{c}', PINK, f'link over the gap, {name}')
            contact(f'BTN_{name}', 'button', 'BB2', c, button=name.lower(), label=name, color=color)
            part(f'RK_{name}', 'resistor', [f'BB2:a{c + 2}', f'BB2:B+{c + 2}'], ohms=KEY_OHMS)

    contact('BTN_GAME', 'button', 'BB2', GAME_COL, button='game', label='GAME', color='#3b7ddd')
    wire(pin(GAME), f'BB2:e{GAME_COL}', PINK, 'GAME button')
    wire(f'BB2:e{GAME_COL + 2}', f'BB2:T-{GAME_COL + 2}', BLACK, 'ground of the GAME button')

    for n, c in enumerate(BUZZER_COL):
        part(f'BUZZER{n + 1}', 'buzzer', [f'BB2:f{c + 3}', f'BB2:f{c}'], label=f'BUZZER {n + 1}', buzzer=n)
        part(f'RB{n + 1}', 'resistor', [f'BB2:j{c + 6}', f'BB2:j{c + 3}'], ohms=BUZZER_OHMS)
        wire(pin(BUZZERS[n]), f'BB2:i{c + 6}', TEAL, f'buzzer {n + 1}')
        wire(f'BB2:j{c}', f'BB2:T-{c}', BLACK, f'ground of buzzer {n + 1}')

    # the commons and ground on the power rails, and the short links across the gap in the middle of a rail
    wire(pin(LEDCOM), 'BB1:T+59', WHITE, 'LEDCOM')
    wire('BB1:T+31', 'BB1:T+33', WHITE, 'LEDCOM rail link')
    wire('BB1:T+61', 'BB2:T+3', WHITE, 'LEDCOM, on to board 2')
    wire(pin(KEYCOM), 'BB1:B+59', GREY, 'KEYCOM', 'middle')
    wire('BB1:B+30', 'BB1:B+33', GREY, 'KEYCOM rail link')
    wire('BB1:B+61', 'BB2:B+3', GREY, 'KEYCOM, on to board 2')
    wire(pin('GND'), 'BB2:T-28', BLACK, 'ground')
    wire('BB2:T-31', 'BB2:T-33', BLACK, 'ground rail link')
    return parts, wires


# ------------------------------------------------------------------ electrical check
def _split_hole(h):
    bb, name = h.split(':')
    cut = 2 if name[1] in '+-' else 1
    return bb, name[:cut], int(name[cut:])


def _strip(h):
    """The metal strip under a hole (rails are treated as split in the middle, like many real boards)."""
    if h.startswith('LP'):
        return h
    bb, row, col = _split_hole(h)
    if row in RAILS:
        if col not in RAIL_COLS:
            raise ValueError(f'{h}: there is no rail hole at this column')
        return f'{bb}:{row}{"left" if col < 32 else "right"}'
    if row not in ROWS or not 1 <= col <= 63:
        raise ValueError(f'{h}: no such hole')
    return f'{bb}:{"lower" if row < "f" else "upper"}{col}'


class _Nets:
    def __init__(self):
        self.up = {}

    def find(self, x):
        while self.up.setdefault(x, x) != x:
            x = self.up[x]
        return x

    def join(self, a, b):
        self.up[self.find(a)] = self.find(b)


def nets(parts, wires):
    """Connections with every button released: a button joins nothing."""
    n = _Nets()
    for w in wires:
        n.join(_strip(w['a']), _strip(w['b']))
    return n


def check(parts=None, wires=None):
    """List of wiring mistakes (empty = the breadboard is the simulated circuit)."""
    if parts is None:
        parts, wires = build()
    bad, used = [], {}
    for owner, holes in [(p['id'], p['holes']) for p in parts] + [(w['id'], (w['a'], w['b'])) for w in wires]:
        for h in holes:
            if h in used:
                bad.append(f'{h} is used by {used[h]} and {owner}')
            used[h] = owner
    for p in parts:                                 # does the real part fit?
        rows, cols = zip(*[_split_hole(h)[1:] for h in p['holes']])
        apart = {'key': BUTTON_SPAN, 'button': BUTTON_SPAN, 'led': 1}.get(p['type'])
        if apart and (rows[0] != rows[1] or cols[1] - cols[0] != apart):
            bad.append(f'{p["id"]}: its legs do not fit into {" and ".join(p["holes"])}')
        if p['type'] in ('key', 'button'):          # its body hides the holes around it
            (x1, y), (x2, _) = map(position, p['holes'])
            for h, owner in used.items():
                if not h.startswith('LP') and owner != p['id']:
                    x, y2 = position(h)
                    if abs(x - (x1 + x2) / 2) < 3.4 and abs(y2 - y) < 3.4:
                        bad.append(f'{h} ({owner}) is under {p["id"]}')
    n = nets(parts, wires)
    P = {p['id']: p for p in parts}
    ends = lambda id_: [n.find(_strip(h)) for h in (P[id_]['holes'][0], P[id_]['holes'][-1])]
    pin = lambda p: n.find(_pin('LP1', p))

    def chain(first, resistor, start, end, ohms):
        """start -- first -- resistor -- end. An LED must have its long leg at the start."""
        a, b = ends(first)
        if P[first]['type'] != 'led' and a != start:
            a, b = b, a
        if a != start or a == b or b in (start, end) or set(ends(resistor)) != {b, end}:
            bad.append(f'{first} and {resistor}: not connected as drawn in the circuit')
        if P[resistor]['ohms'] != ohms:
            bad.append(f'{resistor}: {P[resistor]["ohms"]} ohm instead of {ohms}')

    for k in range(8):
        chain(f'LED_{k}', f'RL_{k}', pin(NOTES[k]), pin(LEDCOM), LED_OHMS)
        chain(f'KEY{k}', f'RK_{k}', pin(NOTES[k]), pin(KEYCOM), KEY_OHMS)
    for name, line in MODES.items():
        chain(f'LED_{name}', f'RL_{name}', pin(line), pin(LEDCOM), LED_OHMS)
        if name != 'FREE':
            chain(f'BTN_{name}', f'RK_{name}', pin(line), pin(KEYCOM), KEY_OHMS)
    if set(ends('BTN_GAME')) != {pin(GAME), pin('GND')}:
        bad.append('BTN_GAME: not connected between its pin and ground')
    for i, out in enumerate(BUZZERS, 1):
        chain(f'BUZZER{i}', f'RB{i}', pin('GND'), pin(out), BUZZER_OHMS)
    groups = {}                                     # every header pin is a net of its own
    for sig in PIN_OF:
        groups.setdefault(pin(sig), []).append(sig)
    return bad + [f'short circuit: {g}' for g in groups.values() if len(g) > 1]


# ------------------------------------------------------------------ data for the 3D page
def position(h):
    """(x, y) in mm. y grows away from the player."""
    if h.startswith('LP'):
        lp, name = h.split(':')
        j, num = name.split('.')
        num = int(num)
        x, y = LP_POS[lp]
        ref = next(p for p in G.PARTS if p[0] == j)
        k = num - 1 if j == 'J1' else 20 - num
        return x + ref[2], y + ref[3] + (4.5 - k) * PITCH
    bb, row, col = _split_hole(h)
    return BB_X[bb] + (col - 32) * PITCH, RAILS[row] if row in RAILS else ROWS[row]


def describe(h):
    if h.startswith('LP'):
        lp, name = h.split(':')
        return f'{PAGE["lpNames"][lp]} {SIGNAL[name]} ({name.replace(".", " pin ")})'
    bb, row, col = _split_hole(h)
    if row in RAILS:
        side, color = ('top', 'red') if row == 'T+' else ('top', 'blue') if row == 'T-' else \
            ('bottom', 'red') if row == 'B+' else ('bottom', 'blue')
        return f'board {bb[2]} {side} {color} rail, column {col}'
    return f'board {bb[2]} hole {row}{col}'


def _short(h):
    """Name of a hole or pin for a small label."""
    if h.startswith('LP'):
        return SIGNAL[h.split(':')[1]]
    _, row, col = _split_hole(h)
    return f'{"red" if row[1] == "+" else "blue"} rail {col}' if row in RAILS else f'{row}{col}'


# ------------------------------------------------------------------ building it from zero
UNPLUG = 'Pull the USB cable out before you add parts. Plug it in only for a test.'


def guide():
    """The steps of the Build tab. Every part and every wire of build() comes exactly once.

    Step: title, text (paragraphs), figure, items, test (what to do), wrong (what to look at if it fails).
    Item: id of the part or wire, what, ends = [what goes in, place, short name], note.
    """
    parts, wires = build()
    P, W = {p['id']: p for p in parts}, {w['name']: w for w in wires}
    left = {**P, **{w['id']: w for w in wires}}

    def item(id_, note=''):
        p = left.pop(id_)
        if 'type' not in p:
            h = [p['a'], p['b']]
            what = p['name'][0].upper() + p['name'][1:]
            kind, tags = ('wire' if h[0].startswith('LP') else 'link'), ['One end', 'Other end']
            if h[0].startswith('LP'):
                tags = ['LaunchPad end', 'Breadboard end']
                what = f'Wire from {_short(h[0])}: {p["name"]}'
        else:
            h, kind = p['holes'], p['type']
            tags = {'led': ['Long leg (+)', 'Short leg (−)'], 'buzzer': ['Leg with the + mark', 'Other leg']}.get(kind, ['One leg', 'Other leg'])
            what = {'led': f'{p.get("color", "").capitalize()} LED', 'key': f'Button for {p.get("label")}', 'button': f'{p.get("label")} button',
                    'buzzer': f'Buzzer {p.get("buzzer", 0) + 1}', 'resistor': f'Resistor {"1 kΩ" if p.get("ohms") == 1000 else "220 Ω"}'}[kind]
            note = note or {'led': 'The LED only lights this way round. The flat side of its rim is at the short leg.',
                            'key': 'One empty hole stays free between the two legs. Either way round is fine.',
                            'button': 'One empty hole stays free between the two legs. Either way round is fine.',
                            'buzzer': 'If your buzzer has no + mark, either way round is fine.',
                            'resistor': 'Either way round is fine. '
                                        + ('Colours: brown, black, red, gold.' if p.get('ohms') == 1000 else 'Colours: red, red, brown, gold.')}[kind]
        kind = 'button' if kind == 'key' else 'r1000' if p.get('ohms') == 1000 else 'r220' if p.get('ohms') else kind
        return dict(id=id_, what=what, kind=kind, ends=[[t, describe(x).replace('MCU ', 'pin '), _short(x)] for t, x in zip(tags, h)], note=note)

    w = lambda name, note='': item(W[name]['id'], note)
    steps = []

    def step(title, text, items=(), test='', wrong=(), **kw):
        steps.append(dict(title=title, text=text, items=list(items), test=test, wrong=list(wrong), **kw))

    count = lambda f: sum(1 for p in parts if f(p))
    pins = sum(1 for x in wires if x['a'].startswith('LP'))
    leds = {c: count(lambda p: p['type'] == 'led' and p['color'] == c) for c in ('green', 'red', 'yellow')}
    step('Check your parts', ['Put everything on the table and tick it off. Colours of wires and LEDs do not matter for the circuit, '
                              'but the same colours as in the picture make it much easier to find a mistake.'],
         kit=['MSP-EXP430G2ET LaunchPad and its USB cable', '2 breadboards with 830 holes (columns 1 to 63)',
              f'{count(lambda p: p["type"] in ("key", "button"))} push buttons with two legs',
              f'{sum(leds.values())} LEDs 5 mm: ' + ', '.join(f'{n} {c}' for c, n in leds.items()),
              f'{count(lambda p: p.get("ohms") == 1000)} resistors 1 kΩ (brown, black, red, gold)',
              f'{count(lambda p: p.get("ohms") == 220)} resistors 220 Ω (red, red, brown, gold)', f'{count(lambda p: p["type"] == "buzzer")} passive buzzers',
              f'{pins} female-male jumper wires, for the LaunchPad', f'{len(wires) - pins} male-male wires. '
              f'{sum("over the gap" in x["name"] for x in wires)} of them only cross the middle gap: cut-off resistor legs work too'],
         figures=['led', 'button', 'resistor'])
    step('Know the breadboard', ['The 5 holes a to e of one column are one piece of metal inside. So are f to j. The gap in the middle separates them.',
                                 'The long red and blue rails run along the edges. On many boards they are cut in the middle, so we join the halves with short wires.',
                                 'Lay the boards side by side like in the picture: column 1 on the left, row a on your side. The LaunchPad goes behind them, USB plug away from you.',
                                 'In the rails, any hole near the given column is fine if it is on the same colour and the same half of the board.'],
         figures=['breadboard'])
    step('Prepare the LaunchPad', ['Take these jumpers off, because they connect our pins to other things on the LaunchPad. Keep them in a bag. '
                                   'All other jumpers stay on: they are needed for power and for loading the program.',
                                   'Then load firmware/instrument.asm with Code Composer Studio, like in the lab, while nothing else is connected. '
                                   'The program stays in the chip when you unplug it.'],
         [dict(id='JUMPERS', what='Take off 7 jumpers', kind='jumpers', ends=[['LED jumpers', 'J6 and J7', ''], ['RGB LED jumpers', 'all 3 of J8', ''],
               ['Serial port jumpers', 'RXD and TXD in the J101 row', '']], note='Pull them straight up.')])
    step('Connect the rails', [UNPLUG, 'Three rails do all the shared work: LEDCOM for all LEDs, KEYCOM for the buttons and GND for ground.'],
         [w('LEDCOM rail link'), w('LEDCOM, on to board 2'), w('KEYCOM rail link'), w('KEYCOM, on to board 2'), w('ground rail link'),
          w('LEDCOM'), w('KEYCOM'), w('ground', 'This is the only ground wire that goes to the LaunchPad.')])
    step('First light: FREE', [UNPLUG, 'This small circuit shows that the program, the pin and the LEDCOM rail work.'],
         [item('LED_FREE'), item('RL_FREE'), w('FREE line')],
         'Plug in the USB cable. The green FREE LED lights up and stays on.',
         ['Turn the LED around: the long leg belongs on the left.', 'Is LEDCOM on P2.0 and is its rail joined to board 2?', 'Is the program in the chip? Press the reset button S2 once.'])
    for n in (1, 2):
        step(f'Buzzer {n}', [UNPLUG], [item(f'BUZZER{n}'), item(f'RB{n}'), w(f'ground of buzzer {n}'), w(f'buzzer {n}')])
    for k in range(8):
        name = NAMES[k] if 0 < k < 7 else ('low ' if not k else 'high ') + NAMES[k]
        c = KEY_COL + 6 * k
        step(f'Key {k + 1}: {name}', [UNPLUG, f'Everything for this key is in columns {c} to {c + 2} of board 1.'] +
             (['The short wire over the gap is what a button with four legs would do by itself.'] if not k else []),
             [item(f'LED_{k}'), item(f'RL_{k}'), item(_wire_at(wires, f'BB1:f{c}')), item(f'KEY{k}'), item(f'RK_{k}'), item(_wire_at(wires, f'BB1:j{c}'))],
             f'Plug in the USB cable and press {name}. Its LED lights and both buzzers play the note, the second one an octave higher.',
             ['Sound but no light: turn the LED around, then check its resistor.', 'Nothing at all: check the wire over the gap, the resistor of the button and KEYCOM on P2.2.',
              'Another note plays: the wire is on the wrong LaunchPad pin.', 'Light but no sound: check the wires of the buzzers.'])
    for name, test in (('REC', 'Press REC: the red LED lights. Play a few notes and press REC again: green comes back.'),
                       ('PLAY', 'Press PLAY: the yellow LED lights and your recording plays.')):
        c = MODE_COL[name]
        step(f'{name} button', [UNPLUG, f'The same circuit as a key, in columns {c} to {c + 2} of board 2.'],
             [item(f'LED_{name}'), item(f'RL_{name}'), w(f'link over the gap, {name}'), item(f'BTN_{name}'), item(f'RK_{name}'), w(f'{name} line')],
             'Plug in the USB cable. ' + test, ['No light: turn the LED around, then check its resistor.', 'No reaction: check the wire over the gap and the KEYCOM rail of board 2.'])
    step('GAME button', [UNPLUG, 'This button has no LED and no resistor. It connects its pin to ground.'],
         [item('BTN_GAME'), w('ground of the GAME button'), w('GAME button')],
         'Plug in the USB cable and press GAME: all three mode LEDs light, and an LED lights for every key that has a song.',
         ['No reaction: press S1 on the LaunchPad, it does the same. If S1 works, check the two wires of the button.'])
    step('Final test', ['Everything is in place. Go through this list once with the USB cable plugged in.'],
         kit=['Press each key alone: right LED, both buzzers', 'Hold two keys: each buzzer plays one of the notes', 'Record something, then play it back',
              'Hold PLAY and press a key: a song plays. PLAY stops it', 'Press GAME, choose a song with a key and follow the lights'],
         test='All of it works? Then your instrument is finished.')
    if left:
        raise ValueError('The building steps forget ' + ', '.join(left))
    return steps


def _wire_at(wires, hole):
    return next(w['id'] for w in wires if hole in (w['a'], w['b']))


def _launchpad():
    """The existing G2ET model (TI design files) as convex boxes: points, faces, colour, role."""
    scene = Scene()
    boxes = []
    for g in scene.groups:
        for b in g.boxes:
            idx = sorted({i for f in b.faces for i in f[0]})
            local = {v: i for i, v in enumerate(idx)}
            role = list(b.faces[0][6]) if b.faces[0][6] else None
            shunt = None
            if g.name in ('J6', 'J7', 'J8', 'J101') and b.order in (2, 3):
                shunt = b.tag[2:] if b.tag else g.name          # RXD and TXD are tagged in the model
            boxes.append(dict(p=[round(c, 3) for i in idx for c in scene.V[i]],
                              f=[[local[i] for i in f[0]] for f in b.faces], c=b.faces[0][3], g=g.name,
                              role=role, shunt=shunt, only=list(b.only) if b.only else None))
    return boxes


def page_data():
    """Everything the 3D page needs, as one JSON-friendly dict."""
    parts, wires = build()
    n = nets(parts, wires)
    net = lambda h: n.find(_strip(h))
    for p in parts:
        p['at'] = [position(h) for h in p['holes']]
        p['nets'] = sorted({net(h) for h in p['holes']})
        p['where'] = [describe(h) for h in p['holes']]
    for w in wires:
        w['at'] = [position(w['a']), position(w['b'])]
        w['nets'] = [net(w['a'])]
        w['where'] = [describe(w['a']), describe(w['b'])]
    return dict(PAGE, parts=parts, wires=wires, guide=guide(), bb=BB_X, rows=ROWS, rails=RAILS, railCols=RAIL_COLS,
                launchpad=_launchpad(),
                board=dict(w=G.W, h=G.H, t=G.T, outline=G.OUTLINE, silk=G.SILK_TOP, fill=G.SILK_TOP_FILL,
                           pads=G.PADS_TOP))
