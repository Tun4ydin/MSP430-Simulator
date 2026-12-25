"""The Songs page: a library of music files, and the choice of eight of them for the instrument.

The simulator server (msp430sim/instrument_server.py) shows it under /songs. Standard library only:
the heavy work happens in listen.py (notes in the recording) and match.py (beats, and a note file of the same song
from the collection of collect.py), which run as separate programs in song_tool/.venv.
"""
import hashlib
import json
import os
import queue
import re
import subprocess
import sys
import threading
import uuid
from pathlib import Path

from . import arrange, collect, firmware, midi

HERE = Path(__file__).resolve().parent
PYTHON = HERE / '.venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
INSTALLED = HERE / '.venv' / 'installed'
KINDS = {'.mp3': 'audio/mpeg', '.wav': 'audio/wav', '.flac': 'audio/flac', '.ogg': 'audio/ogg', '.m4a': 'audio/mp4', '.aac': 'audio/aac'}
NOTE_FILES = ('.mid', '.midi')
MAX_FILE = 80_000_000
JSON = 'application/json'


class Problem(Exception):
    """Something the user should read."""


def without_id(name):
    """Video downloaders put the id of the video into the file name: Song [ZD6rXLXZOEI].mp3"""
    m = re.search(r'\s*\[([\w -]{11})\]$', name)
    if m and re.search(r'\d|_|[a-z][A-Z]', m[1]):
        return name[:m.start()]
    return re.sub(r'\s*\[[\w -]{0,11}$', '', name) if len(name) == 60 else name


def neat(name):
    """File name -> song name."""
    name = without_id(Path(name.replace('\\', '/')).stem).replace('_', ' ')
    name = re.sub(r'[(\[][^)\]]*(official|lyric|audio|video|remaster|\bhd\b|\bhq\b|\b4k\b|kbps)[^)\]]*[)\]]', '', name, flags=re.I)
    return ' '.join(name.split())[:60] or 'Song'


class Tool:
    def __init__(self, path, reload=lambda: None, library=HERE / 'library'):
        firmware.FIRMWARE = Path(path)
        self.reload = reload                        # tells the simulator that there is new firmware
        self.folder = Path(library)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.songs = {s['id']: s for s in json.loads((HERE / 'ready_songs.json').read_text(encoding='utf-8'))}
        self.ready = list(self.songs)
        for f in sorted(self.folder.glob('*.json'), key=lambda f: f.stat().st_mtime):
            if re.fullmatch('[0-9a-f]{12}', f.stem):
                try:
                    self.songs[f.stem] = json.loads(f.read_text(encoding='utf-8'))
                except ValueError:
                    print(f'  Songs: {f} is damaged and is left out')
        self.jobs = {}                              # id -> text of the step in progress
        self.queue = queue.Queue()
        self.running = None                         # (id, process)
        self.setup = None                           # last line of a running installation
        self.setup_error = ''
        self.base = (None, 0)
        for i, s in self.songs.items():
            if self.mine(i) and not s.get('heard') and not s.get('error'):
                self.start(i)
        self.catch_up()
        threading.Thread(target=self.work, daemon=True).start()

    def catch_up(self):
        """Look for note files of the songs that were converted before there was a collection."""
        with self.lock:
            for i, s in self.songs.items():
                h = s.get('heard')
                if self.mine(i) and h and h['melody'] and i not in self.jobs and ('beats' not in h or collect.NOTES.exists() and not h.get('searched')):
                    s['name'] = without_id(s['name']) or s['name']
                    self.start(i)

    # --- library ---
    def mine(self, i):
        return i in self.songs and i not in self.ready

    def get_song(self, i):
        if i not in self.songs:
            raise Problem('This song is not in the library any more.')
        return self.songs[i]

    def save(self, i):
        temp = self.folder / f'{i}.new'
        temp.write_text(json.dumps(self.songs[i], ensure_ascii=False), encoding='utf-8')
        os.replace(temp, self.folder / f'{i}.json')

    def keys(self):
        """Which song belongs to which key."""
        try:
            keys = json.loads((self.folder / 'keys.json').read_text())
        except (OSError, ValueError):
            keys = self.ready
        keys = [k if self.songs.get(k, {}).get('song') else None for k in keys[:8]]
        return keys + [None] * (8 - len(keys))

    def base_size(self):
        """Bytes of the firmware without songs."""
        when = firmware.FIRMWARE.stat().st_mtime_ns
        if self.base[0] != when:
            self.base = (when, firmware.build([None] * 8)[1])
        return self.base[1]

    def overview(self):
        with self.lock:
            songs = []
            for i, s in self.songs.items():
                state = 'work' if i in self.jobs and not s.get('heard') else 'error' if s.get('error') else 'ok' if s.get('song') else 'empty'
                songs.append(dict(id=i, name=s['name'], by=s.get('by', ''), mine=self.mine(i), state=state, text=self.jobs.get(i) or s.get('error', ''),
                                  size=sum(arrange.size(s[k]) for k in ('song', 'game') if s.get(k)), points=(s.get('game') or {}).get('per', 0) * 8))
            try:
                text = firmware.FIRMWARE.read_text(encoding='utf-8')
                base, current, problem = self.base_size(), firmware.block([self.songs.get(k) for k in self.keys()]) in text, ''
            except (OSError, firmware.FirmwareError) as e:
                base, current, problem = 0, False, str(e)
            return dict(songs=songs, keys=self.keys(), current=current, base=base, total=firmware.TOP - firmware.FLASH, problem=problem,
                        installed=INSTALLED.exists(), notes=collect.NOTES.exists(), setup=self.setup, setup_error=self.setup_error)

    def details(self, i):
        with self.lock:
            s = self.get_song(i)
            if not s.get('song') and not s.get('heard'):
                raise Problem('This song is not converted yet.')
            out = dict(id=i, name=s['name'], mine=self.mine(i), voices=arrange.play(s['song']) if s.get('song') else [[], []],
                       size=sum(arrange.size(s[k]) for k in ('song', 'game') if s.get(k)), points=(s.get('game') or {}).get('per', 0) * 8)
            if s.get('heard'):
                h = s['heard']
                v = arrange.view(h, s['set'])
                out.update(set=s['set'], seconds=v['seconds'], level=arrange.loudness(h, s['set']), melody=v['melody'], longest=arrange.LONGEST,
                           sync=s.get('sync') or [s['set']['start'] + s.get('begin', 0), 1], pace=s.get('pace', 1), snapped=s.get('snapped', False),
                           beats=len(v['beats']) > 8, recording=bool(h['melody']), sung=h['sung'],
                           files=[dict(title=f['title'], artist=f['artist'], source=f['source'], voices=[x['name'] for x in f['voices']]) for f in h.get('files', [])])
            return out

    def add(self, name, body):
        kind = Path(name).suffix.lower()
        if kind not in KINDS and kind not in NOTE_FILES:
            raise Problem('Use an MP3, M4A, WAV, FLAC or OGG file, or a MIDI file.')
        if not body:
            raise Problem('This file is empty.')
        mark = hashlib.sha256(body).hexdigest()
        with self.lock:
            same = next((i for i, s in self.songs.items() if s.get('mark') == mark), None)
            if same:
                if self.songs[same].get('error'):
                    self.start(same)
                return dict(id=same)
            alone = kind in NOTE_FILES and self.note_file(name, body)
            i = uuid.uuid4().hex[:12]
            (self.folder / f'{i}{kind}').write_bytes(body)
            self.songs[i] = dict(id=i, name=neat(name), file=f'{i}{kind}', mark=mark)
            if alone:                               # nothing to listen to: the notes are all there
                heard = dict(seconds=alone['seconds'], sung=False, melody={}, bass=[], level=[], beats=[], steady=False, files=[alone])
                self.finish(i, heard)
            else:
                self.save(i)
                self.start(i)
            return dict(id=i)

    @staticmethod
    def note_file(name, body):
        try:
            song = midi.read(body)
            return dict(midi.tune(song), title=neat(name), artist='', source='own', beats=song['beats'], seconds=song['seconds'])
        except midi.MidiError as e:
            raise Problem(str(e))

    def attach(self, i, name, body):
        """The user's own note file for a song of the library."""
        found = self.note_file(name, body)
        with self.lock:
            s = self.get_song(i)
            if not self.mine(i) or not s.get('heard'):
                raise Problem('This song is not converted yet.')
            if i in self.jobs:
                raise Problem('Wait until the search for this song is finished.')
            if not s['heard']['melody']:
                s['heard']['files'].insert(0, found)
                self.finish(i, s['heard'])
            else:
                file = f'{i}-{uuid.uuid4().hex[:6]}.mid'
                (self.folder / file).write_bytes(body)
                s['own'] = [dict(file=file, name=neat(name))] + s.get('own', [])[:4]
                self.save(i)
                self.start(i)
            return {}

    def delete(self, i):
        with self.lock:
            if not self.mine(i):
                raise Problem('The songs that came with the project stay in the library.')
            if self.running and self.running[0] == i:
                self.running[1].kill()
            s = self.songs.pop(i)
            self.jobs.pop(i, None)
            for f in [*self.folder.glob(f'{i}-*.mid'), self.folder / s['file'], self.folder / f'{i}.json']:
                if f.exists():
                    f.unlink()
            return {}

    def rename(self, i, name):
        with self.lock:
            s = self.get_song(i)
            if self.mine(i) and str(name).strip():
                s['name'] = ' '.join(str(name).split())[:60]
                self.save(i)
                h = s.get('heard')                  # perhaps the collection knows it by this name
                if h and h['melody'] and i not in self.jobs and not any(f['source'] != 'own' for f in h.get('files', [])):
                    self.start(i)
            return dict(name=s['name'])

    def change(self, i, settings):
        with self.lock:
            s = self.get_song(i)
            if not s.get('heard'):
                raise Problem('This song is not converted yet.')
            s['set'] = arrange.check(settings, s['heard'], s['set'])
            s.update(arrange.arrange(s['heard'], s['set']))
            self.save(i)
            return self.details(i)

    def put(self, keys):
        """Write the chosen songs into the firmware and start it in the simulator."""
        with self.lock:
            keys = [k or None for k in keys]
            if len(keys) != 8:
                raise Problem('Eight keys are needed.')
            chosen = [self.get_song(k) if k else None for k in keys]
            for s in chosen:
                if s and not s.get('song'):
                    raise Problem(f'"{s["name"]}" has no notes yet.')
            used = firmware.write(chosen)
            (self.folder / 'keys.json').write_text(json.dumps(keys))
        self.reload()
        return dict(used=used)

    # --- conversion, one song after the other ---
    def start(self, i):
        self.songs[i].pop('error', None)
        self.jobs[i] = 'Waiting'
        self.queue.put(i)

    def work(self):
        while True:
            i = self.queue.get()
            while not INSTALLED.exists():
                if i in self.jobs:
                    self.jobs[i] = 'Waiting for the converter to be installed'
                threading.Event().wait(1)
            try:
                self.convert(i)
            except Exception as e:                  # the next song must still get its turn
                self.finish(i, error=f'The conversion failed: {e}')

    def convert(self, i):
        with self.lock:
            s = self.songs.get(i)
            if i not in self.jobs or not s:
                return
            heard, name, own = s.get('heard'), s['name'], [o['file'] for o in s.get('own', [])]
            path = str(self.folder / s['file'])
        notes, found = self.folder / f'{i}.notes', self.folder / f'{i}.found'
        whole = not heard
        try:
            if whole:
                error = self.program(i, True, 'listen.py', path, notes)
                if error:
                    return self.finish(i, error=error)
                heard = json.loads(notes.read_text())
            else:
                notes.write_text(json.dumps(dict(seconds=heard['seconds'], sung=heard['sung'], melody=heard['melody'])))
            error = self.program(i, whole, 'match.py', path, notes, found, name, *[self.folder / o for o in own])
            more = dict(beats=heard.get('beats', []), steady=heard.get('steady', False), files=heard.get('files', []), searched=True) if error else json.loads(found.read_text())
            self.finish(i, {**heard, **more})
        finally:
            for f in (notes, found):
                if f.exists():
                    f.unlink()

    def program(self, i, whole, name, *files):
        """Runs listen.py or match.py and shows its steps. -> error text or '' """
        with self.lock:
            if i not in self.jobs:
                return 'Deleted'
            p = subprocess.Popen([str(PYTHON), str(HERE / name), *map(str, files)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding='utf-8')
            self.running = (i, p)
        error = ''
        for line in p.stdout:
            m = re.match(r'@(\w+) (.*)', line)
            if m and m[1] == 'error':
                error = m[2]
            elif m:
                with self.lock:
                    if i in self.jobs:
                        self.jobs[i] = m[2] + (f' ({int(m[1]) + 1} of 7)' if whole else '')
        p.wait()
        with self.lock:
            self.running = None
        return error or ('The conversion stopped. There may be too little free memory on this computer.' if p.returncode else '')

    def finish(self, i, heard=None, error=None):
        with self.lock:
            self.jobs.pop(i, None)
            s = self.songs.get(i)
            if not s:
                return
            if heard:
                names = {o['file']: o['name'] for o in s.get('own', [])}
                last = next(iter(names), None)      # the newest file of the user is the one to use
                heard.get('files', []).sort(key=lambda f: f['title'] != last)
                for f in heard.get('files', []):
                    f['title'] = names.get(f['title'], f['title'])
                s['heard'], s['set'] = heard, arrange.renew(heard, s.get('set'), s.get('heard'))
                s.pop('begin', None)
                s.update(arrange.arrange(heard, s['set']))
            else:
                s['error'] = error
            self.save(i)

    # --- installation ---
    def install(self):
        with self.lock:
            if self.setup is None:
                self.setup, self.setup_error = 'Starting', ''
                threading.Thread(target=self.run_setup, daemon=True).start()
        return {}

    def run_setup(self):
        for script, there in (('install.py', INSTALLED), ('collect.py', collect.NOTES)):
            if there.exists():
                continue
            p = subprocess.Popen([sys.executable, str(HERE / script)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                 encoding='utf-8', errors='replace')
            last = ''
            for line in p.stdout:
                if line.strip():
                    last = self.setup = line.strip()[:200]
            if p.wait():
                self.setup_error = last
                break
        self.setup = None
        self.catch_up()

    # --- requests: (status, content type, body) ---
    def get(self, path):
        try:
            if path == '/songs':
                return 200, 'text/html', (HERE / 'songs.html').read_bytes()
            if path == '/songs/list':
                return self.answer(self.overview())
            m = re.fullmatch(r'/songs/(song|audio)/([\w]+)', path)
            if m and m[1] == 'song':
                return self.answer(self.details(m[2]))
            if m and self.mine(m[2]) and Path(self.songs[m[2]]['file']).suffix in KINDS:
                f = self.folder / self.songs[m[2]]['file']
                return 200, KINDS[f.suffix], f.read_bytes()
        except (Problem, OSError) as e:
            return self.answer(dict(error=str(e)), 400)
        return 404, 'text/plain', b'Not found'

    def post(self, path, name, body):
        try:
            if path == '/songs/add':
                return self.answer(self.add(name, body))
            m = re.fullmatch(r'/songs/attach/(\w+)', path)
            if m:
                return self.answer(self.attach(m[1], name, body))
            m = json.loads(body or b'{}')
            if path == '/songs/change':
                return self.answer(self.change(m['id'], m['set']))
            if path == '/songs/rename':
                return self.answer(self.rename(m['id'], m['name']))
            if path == '/songs/delete':
                return self.answer(self.delete(m['id']))
            if path == '/songs/put':
                return self.answer(self.put(m['keys']))
            if path == '/songs/install':
                return self.answer(self.install())
        except (Problem, firmware.FirmwareError, OSError) as e:
            return self.answer(dict(error=str(e)), 400)
        except (ValueError, KeyError, TypeError, AttributeError):
            return self.answer(dict(error='The page sent something unexpected. Load it again.'), 400)
        return 404, 'text/plain', b'Not found'

    @staticmethod
    def answer(data, status=200):
        return status, JSON, json.dumps(data).encode()
