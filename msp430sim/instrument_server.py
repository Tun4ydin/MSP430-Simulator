"""Browser front panel for the instrument (python3 run.py --instrument).

The simulation runs here in real time. The page only shows LEDs, plays the samples of the two buzzers
and sends key presses, over a WebSocket on 127.0.0.1. The simulation rests while no page is open.
When the folder song_tool is in this repository or next to it, its page (choose the 8 songs) is at /songs.
Standard library only.
"""
import base64
import collections
import hashlib
import json
import re
import struct
import sys
import threading
import time
import webbrowser
from array import array
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import instrument_layout as layout
from .instrument import FirmwareError, Instrument, RATE

HERE = Path(__file__).parent
PAGE = HERE / 'instrument.html'
SCRIPTS = {'/instrument3d.js': HERE / 'instrument3d.js', **{f'/{n}': HERE / 'vendor' / 'three' / n for n in
           ('three.module.js', 'three.core.js', 'OrbitControls.js', 'RoomEnvironment.js')}}
ROOT = Path(__file__).resolve().parent.parent
STEP = 10_000                               # cycles per round: 10 ms
PORT = 8430
LOCAL = {'127.0.0.1', 'localhost'}
MAX_BODY = 80_000_000                       # largest music file

FIRMWARE = 'instrument.asm'


class Client:
    def __init__(self, sock):
        self.sock, self.alive, self.lock = sock, True, threading.Lock()

    def send(self, data, op):
        n = len(data)
        head = bytes([0x80 | op, n]) if n < 126 else struct.pack('>BBH', 0x80 | op, 126, n)
        try:
            with self.lock:
                self.sock.sendall(head + data)
        except OSError:
            self.alive = False


class Engine(threading.Thread):
    """Runs the instrument at real speed while a page is open."""

    def __init__(self, instrument):
        super().__init__(daemon=True)
        self.ins = instrument
        self.clients = []
        self.door = threading.Lock()        # guards the client list
        self.inbox = collections.deque()
        self.wake = threading.Event()
        self.error = None                   # assembler errors after "Reload firmware"
        self.load = 0.0                     # computer time used per simulated second
        self.names = self.song_names()

    def song_names(self):
        """Names of the built-in songs, one per key, from the comments that song_tool writes."""
        found = dict(re.findall(r'^; KEY (\d) [\w ]+? = (.*)$', self.ins.path.read_text(encoding='utf-8'), re.M))
        return ['' if found.get(str(i), 'no song') == 'no song' else found[str(i)] for i in range(8)]

    def join_page(self, client):
        with self.door:
            self.clients.append(client)
            self.wake.set()

    def handle(self, m):
        ins, kind = self.ins, m.get('t')
        if kind == 'key' and m.get('i') in range(8):
            ins.key(m['i'], bool(m.get('d')))
        elif kind == 'button' and m.get('n') in ('rec', 'play', 'game'):
            ins.button(m['n'], bool(m.get('d')))
        elif kind == 'rst':
            ins.reset()
        elif kind == 'power':
            try:
                ins.reload()
                self.error = None
                self.names = self.song_names()
            except FirmwareError as e:
                self.error = str(e)
        elif kind == 'release':
            self.release()

    def release(self):
        for i in range(8):
            self.ins.key(i, False)
        for n in ('rec', 'play', 'game'):
            self.ins.button(n, False)

    def flags(self):
        """For the 3D view: 1 = buzzer 1 sounds, 2 = buzzer 2 sounds."""
        a, b = self.ins.voices()
        return (1 if a else 0) | (2 if b else 0)

    def status(self):
        ins = self.ins
        return dict(voices=ins.voices(), mode=ins.var('mode', 1), count=ins.var('recCount'), full=ins.var('recFull', 1),
                    size=ins.symbols.get('REC_MAX'), score=ins.var('gScore', 1), game=ins.var('gState', 1), songs=self.names, load=round(self.load, 2),
                    error=self.error or '\n'.join(ins.faults()))

    def run(self):
        due, rounds = time.perf_counter(), 0
        while True:
            with self.door:
                self.clients = [c for c in self.clients if c.alive]
                if not self.clients:
                    self.wake.clear()
            if not self.clients:
                self.release()
                self.wake.wait()
                due = time.perf_counter()
                continue
            while self.inbox:
                self.handle(self.inbox.popleft())
            t = time.perf_counter()
            if not self.error:
                self.ins.run(STEP)
            one, two = self.ins.audio()
            pcm = array('h', bytes(4 * len(one)))       # samples of buzzer 1 and 2 in turn
            pcm[::2], pcm[1::2] = one, two
            leds = bytes(int(255 * x) for x in self.ins.leds()) + bytes([self.flags()])
            packet = leds + pcm.tobytes()
            self.load += 0.05 * ((time.perf_counter() - t) / (STEP / 1e6) - self.load)
            rounds += 1
            text = json.dumps(self.status()).encode() if rounds % 15 == 0 else None
            for c in self.clients:
                c.send(packet, 2)
                if text:
                    c.send(text, 1)
            due += STEP / 1e6
            wait = due - time.perf_counter()
            if wait > 0:
                time.sleep(wait)
            elif wait < -0.25:              # the computer was busy: do not try to catch up
                due = time.perf_counter()


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    engine = None
    tool = None                             # the Songs page (song_tool/web.py)

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.headers.get('Host', '').rsplit(':', 1)[0] not in LOCAL:
            return self.send_error(403)
        if self.path == '/ws':
            return self.websocket(self.engine)
        kind = 'text/html'
        if self.path == '/':
            body = PAGE.read_bytes().replace(b'__RATE__', str(RATE).encode())
        elif self.path == '/layout':
            kind, body = 'application/json', json.dumps(layout.page_data()).encode()
        elif self.path in SCRIPTS:
            kind, body = 'text/javascript', SCRIPTS[self.path].read_bytes()
        elif self.tool and self.path.split('/')[1] == 'songs':
            return self.reply(*self.tool.get(self.path))
        else:
            return self.send_error(404)
        self.reply(200, kind, body)

    def do_POST(self):
        self.close_connection = True        # the body may stay unread
        host, origin = self.headers.get('Host', ''), self.headers.get('Origin', '')
        if host.rsplit(':', 1)[0] not in LOCAL or origin != f'http://{host}':       # only our own page
            return self.send_error(403)
        url, size = urlsplit(self.path), self.headers.get('Content-Length', '')
        if not self.tool or not url.path.startswith('/songs/') or not size.isdigit():
            return self.send_error(404)
        if int(size) > MAX_BODY:
            return self.send_error(413)
        try:
            body = self._read(int(size))
        except (OSError, EOFError):
            return
        self.reply(*self.tool.post(url.path, parse_qs(url.query).get('name', [''])[0], body))

    def reply(self, status, kind, body):
        self.send_response(status)
        self.send_header('Content-Type', kind + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def websocket(self, engine):
        key = self.headers.get('Sec-WebSocket-Key')
        origin = self.headers.get('Origin', '')
        if not key or origin.split('://')[-1] != self.headers.get('Host'):   # only our own page
            return self.send_error(403)
        accept = base64.b64encode(hashlib.sha1((key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest())
        self.send_response(101)
        self.send_header('Upgrade', 'websocket')
        self.send_header('Connection', 'Upgrade')
        self.send_header('Sec-WebSocket-Accept', accept.decode())
        self.end_headers()
        self.wfile.flush()
        self.close_connection = True
        client = Client(self.connection)
        engine.join_page(client)
        try:
            while client.alive:
                op, data = self.frame()
                if op == 8:
                    break
                if op == 9:
                    client.send(data, 10)
                elif op == 1:
                    m = json.loads(data)
                    if isinstance(m, dict):
                        engine.inbox.append(m)
        except (OSError, EOFError, ValueError):
            pass
        client.alive = False
        engine.inbox.append({'t': 'release'})

    def frame(self):
        a, b = self._read(2)
        n = b & 127
        if n == 126:
            n = struct.unpack('>H', self._read(2))[0]
        if n > 1000 or not b & 128:
            raise ValueError('unexpected frame')
        mask, data = self._read(4), self._read(n)
        return a & 15, bytes(x ^ mask[i & 3] for i, x in enumerate(data))

    def _read(self, n):
        data = self.rfile.read(n)
        if len(data) < n:
            raise EOFError
        return data


def serve(files=(), open_page=True, port=PORT):
    """Start the instrument. Returns (exit code, message) like the other CLI commands."""
    places = [Path(f) for f in files] or [d / FIRMWARE for d in (ROOT.parent / 'firmware', ROOT / 'firmware')]
    path = next((p for p in places if p.is_file()), None)
    if len(files) > 1 or not path:
        return 1, f'Usage: python3 run.py --instrument [{FIRMWARE}]\nNot found: ' + ', '.join(map(str, places))
    mistakes = layout.check()
    if mistakes:
        return 1, 'The breadboard layout does not match the circuit:\n  ' + '\n  '.join(mistakes)
    try:
        engine = Engine(Instrument(path))
    except FirmwareError as e:
        return 1, str(e)
    Handler.engine = engine
    home = next((d for d in (ROOT.parent, ROOT) if (d / 'song_tool' / 'web.py').is_file()), None)
    if home:
        sys.path.append(str(home))
        from song_tool.web import Tool
        Handler.tool = Tool(path, reload=lambda: engine.inbox.append({'t': 'power'}))
    ThreadingHTTPServer.daemon_threads = True
    try:
        server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    except OSError:                          # port in use: let the system choose
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    engine.start()
    url = f'http://127.0.0.1:{server.server_port}/'
    print('Eight-key musical instrument', f'  Code: {path}', f'  Page: {url}', 'Press Ctrl+C to stop.', sep='\n', flush=True)
    if open_page:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0, ''
