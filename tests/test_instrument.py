"""CENG 329 enstruman: TI sozdizimli cok dosyali proje, Timer1_A / timer cikislari, 74HC595 ve buzzer modeli."""
import math
import unittest
from pathlib import Path

from msp430sim.asm import assemble, assemble_project
from msp430sim.cpu import MSP430
from msp430sim.instrument import Instrument, note_name

PROJECT = Path(__file__).resolve().parent.parent / 'msp430sim' / 'examples' / 'ceng329_instrument'
MS = 8000                      # firmware 8 MHz'de calisir: 1 ms = 8000 cycle


def boot():
    res = assemble_project(PROJECT)
    assert not res.errors, res.errors
    cpu = MSP430()
    cpu.load(res.image)
    inst = Instrument(cpu)
    cpu.run(300 * MS)
    return cpu, inst, res


def tap(cpu, inst, key, on_ms, off_ms):
    inst.press(key)
    cpu.run(on_ms * MS)
    inst.release(key)
    cpu.run(off_ms * MS)


def trace(cpu, inst, ms):
    """Her ms'de buzzer A notasi -> [(nota, sure_ms)]"""
    out = []
    for _ in range(ms):
        cpu.run(MS)
        n = note_name(inst.buzzer('A'))[0] or None
        if out and out[-1][0] == n:
            out[-1][1] += 1
        else:
            out.append([n, 1])
    return out


class AssemblerTI(unittest.TestCase):
    def test_project_assembles(self):
        res = assemble_project(PROJECT)
        self.assertEqual(res.errors, [])
        self.assertEqual({Path(f).name for f in res.files},
                         {'main.asm', 'io.asm', 'sound.asm', 'record.asm', 'game.asm', 'defs.inc'})
        self.assertEqual(res.symbols['tick'], 0x0200)                 # ilk .bss degiskeni RAM basinda
        self.assertEqual(res.image[0xFFF4], bytes([res.symbols['WDT_ISR'] & 0xFF, res.symbols['WDT_ISR'] >> 8]))

    def test_bss_include_end(self):
        res = assemble('''
            .bss  a, 1
            .bss  b, 2, 2
            .bss  buf, 10
            .text
start:      mov.w #b, R4
            mov.w #buf, R5
            jmp   $
            .end
            this line is never read
''')
        self.assertEqual(res.errors, [])
        self.assertEqual((res.symbols['a'], res.symbols['b'], res.symbols['buf']), (0x200, 0x202, 0x204))

    def test_bss_overflow_and_missing_include(self):
        self.assertTrue(assemble('    .bss big, 600\nstart: jmp $\n').errors)
        err = assemble('    .include "nope.inc"\nstart: jmp $\n').errors
        self.assertTrue(err and 'bulunamadi' in err[0][1])

    def test_error_in_included_file_names_file_and_line(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'x.inc').write_text('\n\n    movv r4, r5\n')
            res = assemble('start: nop\n    .include "x.inc"\n', d)
            self.assertEqual(res.errors[0][0], 2)                      # ana dosyadaki .include satiri
            self.assertIn('x.inc:3', res.errors[0][1])


class Timers(unittest.TestCase):
    def test_timer1_toggle_output_and_clock(self):
        res = assemble('''
start:  mov.w #WDTPW|WDTHOLD, &WDTCTL
        clr.b &DCOCTL
        mov.b &CALBC1_8MHZ, &BCSCTL1
        mov.b &CALDCO_8MHZ, &DCOCTL
        mov.w #9090, &TA1CCR0
        mov.w #OUTMOD_4, &TA1CCTL1
        mov.w #TASSEL_2|MC_1, &TA1CTL
        jmp $
''')
        cpu = MSP430()
        cpu.load(res.image)
        cpu.run(200)
        self.assertEqual(cpu.clock_hz(), 8e6)
        period, duty = cpu.ta1.output(1)
        self.assertEqual((period, duty), (2 * 9091, 0.5))
        self.assertAlmostEqual(cpu.clock_hz() / period, 440.0, places=1)
        self.assertIsNone(cpu.ta.output(1))                             # Timer0 durmus

    def test_timer1_interrupt_vector(self):
        res = assemble('''
start:  mov.w #WDTPW|WDTHOLD, &WDTCTL
        mov.w #0x400, SP
        mov.w #100, &TA1CCR0
        mov.w #CCIE, &TA1CCTL0
        mov.w #TASSEL_2|MC_1, &TA1CTL
        bis.w #GIE, SR
        jmp $
isr:    inc.w R4
        reti
        .org TIMER1_A0_VECTOR
        .word isr
        .org RESET_VECTOR
        .word start
''')
        cpu = MSP430()
        cpu.load(res.image)
        cpu.run(1050)
        self.assertGreaterEqual(cpu.r[4], 9)


class InstrumentBoard(unittest.TestCase):
    def test_free_play_both_buzzers_and_led(self):
        cpu, inst, _ = boot()
        self.assertEqual((inst.leds, inst.buzzer('A'), inst.buzzer('B')), (0, None, None))
        for i, (key, note) in enumerate((('K1', 'C4'), ('K3', 'E4'), ('K8', 'C5'))):
            inst.press(key)
            cpu.run(30 * MS)
            idx = int(key[1]) - 1
            self.assertEqual(note_name(inst.buzzer('A'))[0], note)
            self.assertAlmostEqual(inst.buzzer('B'), 2 * inst.buzzer('A'), delta=1.0)   # B bir oktav ustte
            self.assertEqual(inst.leds, 1 << idx)
            inst.release(key)
            cpu.run(30 * MS)
            self.assertEqual((inst.leds, inst.buzzer('A')), (0, None))

    def test_record_and_playback_durations(self):
        cpu, inst, res = boot()
        tap(cpu, inst, 'REC', 40, 300)
        self.assertTrue(inst.status_led)                                # Record: durum LED'i yanik
        melody = (('K3', 300, 100), ('K3', 300, 100), ('K5', 600, 200), ('K1', 150, 50))
        for k, on, off in melody:
            tap(cpu, inst, k, on, off)
        tap(cpu, inst, 'REC', 40, 300)
        self.assertEqual(cpu.mem.rw(res.symbols['rec_count']), 7)
        inst.press('PLAY')
        cpu.run(40 * MS)
        inst.release('PLAY')
        runs = [r for r in trace(cpu, inst, 2600)]
        notes = [(n, d) for n, d in runs if n]
        self.assertEqual([n for n, _ in notes], ['E4', 'E4', 'G4', 'C4'])
        for (n, d), (_, on, _) in zip(notes, melody):
            self.assertLess(abs(d - on), 6, (n, d, on))                # 1.024 ms tick, ms adimlarla olcum
        self.assertEqual(cpu.mem.rw(res.symbols['mode']), 0)            # sonunda Free Play

    def test_595_decoding_matches_firmware_variable(self):
        cpu, inst, res = boot()
        inst.press('K6')
        cpu.run(30 * MS)
        self.assertEqual(inst.leds, cpu.mem.b[res.symbols['led_cur']])
        inst.release('K6')

    def test_key4_release_restores_launchpad_pullup(self):
        cpu, inst, _ = boot()
        inst.press('K4')
        self.assertFalse(cpu.p1.pins() >> 3 & 1)
        inst.release('K4')
        self.assertTrue(cpu.p1.pins() >> 3 & 1)
        inst.detach()
        self.assertNotIn(inst._p2_changed, cpu.p2.listeners)


class Sound(unittest.TestCase):
    def test_synth_spectrum(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest('numpy yok')
        from msp430sim.audio import Synth
        s = Synth(44100, 1.0)
        s.freqs = [440.0, None]
        x = s.render(44100)
        spec = np.abs(np.fft.rfft(x))
        f0 = np.fft.rfftfreq(len(x), 1 / 44100)[int(np.argmax(spec))]
        self.assertTrue(abs(f0 - 440.0) < 2 or abs(f0 - 1320.0) < 2)  # temel veya rezonansa yakin 3. harmonik
        self.assertLessEqual(float(np.abs(x).max()), 1.0)
        s.freqs = [None, None]
        tail = s.render(4410)
        self.assertLess(float(np.abs(tail[-100:]).max()), 1e-9)        # 3 ms rampa ile sustu

    def test_pure_python_synth(self):
        from msp430sim.audio import Synth
        s = Synth(22050, 1.0)
        s.freqs = [1000.0, None]
        b = s.render_py(2205)
        self.assertEqual(len(b), 4410)
        vals = [int.from_bytes(b[i:i + 2], 'little', signed=True) for i in range(0, len(b), 2)]
        crossings = sum(1 for a, c in zip(vals, vals[1:]) if a < 0 <= c)
        self.assertTrue(95 <= crossings <= 101)                         # 100 ms'de ~100 periyot


class Scene3D(unittest.TestCase):
    def test_breadboard_roles(self):
        from msp430sim.board3d import INST_KEYS, INST_LEDS, Scene
        sc = Scene(instrument=True)
        roles = {f[6] for g in sc.groups for b in g.boxes for f in b.faces if f[6]}
        for ref in INST_LEDS:
            self.assertIn(('lens', ref), roles)
        for ref in INST_KEYS:
            self.assertIn(('key', ref), roles)
        self.assertIn(('buzz', 'A'), roles)
        self.assertIn(('buzz', 'B'), roles)
        self.assertGreater(sc.extent[1], 150)
        self.assertEqual(sum(1 for g in sc.groups if g.base), 1)
        self.assertFalse(Scene().instrument)

    def test_window_with_instrument(self):
        try:
            import tkinter as tk
            root = tk.Tk()
        except Exception as e:
            self.skipTest(f'Tk yok: {e}')
        try:
            from msp430sim.board3d import Board3D
            root.withdraw()
            cpu, inst, _ = boot()
            root.cpu, root.running, root.instrument, root.audio = cpu, True, inst, None
            root.refresh = root.do_reset = root.do_run = lambda: None
            b = Board3D(root)
            b.win.withdraw()
            root.update()
            b.render(hq=True)
            b._inst_press('K2')
            cpu.run(30 * MS)
            b.update_state(force=True)
            lens = b.dyn[('lens', 'L2')][0][0]
            self.assertNotEqual(b.cv.itemcget(lens, 'fill'), '')
            self.assertTrue(b.state[('buzz', 'A')])
            self.assertTrue(b.state[('key', 'K2')])
            b._inst_release('K2')
            self.assertFalse(inst.held)
            b.set_instrument(False)
            self.assertFalse(b.scene.instrument)
            b.close()
        finally:
            root.destroy()


if __name__ == '__main__':
    unittest.main()
