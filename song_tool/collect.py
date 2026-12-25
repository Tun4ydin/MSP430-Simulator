#!/usr/bin/env python3
"""Downloads the note collection, once: python3 song_tool/collect.py  (or the button on the Songs page)

Two open collections go into one file, song_tool/notes.db (about 550 MB, the download is 675 MB):

  Lakh MIDI Dataset, clean subset   Colin Raffel, CC BY 4.0, https://colinraffel.com/projects/lmd/
  PDMX                              Long, Novack, Berg-Kirkpatrick, McAuley, CC BY 4.0, https://zenodo.org/records/15571083
                                    only scores that MuseScore lists as public domain without a license conflict

After that all searches happen in this file: no song name leaves the computer. Standard library only.
"""
import csv
import hashlib
import os
import re
import sqlite3
import sys
import tarfile
import tempfile
import unicodedata
import urllib.request
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
NOTES = HERE / 'notes.db'
ZENODO = 'https://zenodo.org/records/15571083/files/'
FILES = {                                        # name -> address, SHA-256
    'clean_midi.tar.gz': ('http://hog.ee.columbia.edu/craffel/lmd/clean_midi.tar.gz', 'de1bb64cbc0cf35545a05b5c3e786aa6890cfa144edffc4b827ff41bf8c33dc5'),
    'mid.tar.gz': (ZENODO + 'mid.tar.gz?download=1', 'e444f9b466f02c9a054d31478c9886847f39c575a65ec45a0aaa1a5ee088c1d1'),
    'PDMX.csv': (ZENODO + 'PDMX.csv?download=1', 'fc2187e7e09185f4b28be57b6478a96a1243a037f8fd13624f17de2d8bfd44bd'),
}


def plain(text):
    """Lower case letters and digits without accents, words separated by one space, "5th" and "No. 5" = "5"."""
    text = text.translate(str.maketrans({'ı': 'i', 'ß': 'ss', 'ø': 'o', 'æ': 'ae', 'ł': 'l', '♯': ' sharp ', '♭': ' flat ', '&': ' and '}))
    text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode().lower()
    text = ' '.join(re.sub(r'[^a-z0-9]+', ' ', re.sub(r"['`]", '', text)).split())
    return re.sub(r'\b(?:no|nr|op) (?=\d)', '', re.sub(r'\b(\d+)(?:st|nd|rd|th)\b', r'\1', text))


# words in file names that say nothing about the song
NOISE = set('official video audio lyrics lyric music hd hq 4k remaster remastered version live feat ft full song visualizer mv kbps mp3 the a an of and in from by with '
            'original movement mvt orchestra philharmonic piano cover arr arranged tutorial'.split())


def search(name, path=NOTES, most=14):
    """Songs of the collection whose names fit: [(id, artist, title, source), ...], best first."""
    if not Path(path).exists():
        return []
    asked = plain(re.sub(r'\[[^\]]*\]?', ' ', name)).split()                # [...] is usually the id of a video
    words = list(dict.fromkeys(w for w in asked if w not in NOISE)) or asked
    if not words:
        return []
    db = sqlite3.connect(f'file:{urllib.request.pathname2url(str(path))}?mode=ro', uri=True)
    try:
        rows = {}
        for joint in (' AND ', ' OR '):
            for r in db.execute('SELECT s.id, s.artist, s.title, s.more, s.source, s.score FROM words JOIN song s ON s.id = words.rowid '
                                'WHERE words MATCH ? ORDER BY bm25(words, 3, 1.5, 1) LIMIT 300', (joint.join(f'"{w}"' for w in words),)):
                rows[r[0]] = r
    finally:
        db.close()
    asked, ranked = set(asked), []
    for i, artist, title, more, source, score in rows.values():
        own = [w for w in plain(title).split() if w not in NOISE] or plain(title).split()
        everything = set(plain(f'{artist} {title} {more}').split())
        if not own:
            continue
        inside = sum(w in asked for w in own) / len(own)                    # is its title in our name?
        covered = sum(w in everything for w in words) / len(words)          # does it explain our name?
        artist_too = any(w in asked for w in plain(artist).split() if len(w) > 2 and w not in NOISE)
        value = inside * covered + 0.25 * artist_too
        if inside * covered >= 0.55 or artist_too and inside >= 0.5 and covered >= 0.4:
            ranked.append((round(value, 3), source == 'lakh', score, i, artist, title, source))
    ranked.sort(reverse=True)
    return [r[3:] for r in ranked[:most]]


def midi(i, path=NOTES):
    db = sqlite3.connect(f'file:{urllib.request.pathname2url(str(path))}?mode=ro', uri=True)
    try:
        return zlib.decompress(db.execute('SELECT midi FROM song WHERE id = ?', (i,)).fetchone()[0])
    finally:
        db.close()


def fetch(name, folder):
    address, right = FILES[name]
    path, h, done, told = Path(folder) / name, hashlib.sha256(), 0, 0
    if not path.exists():
        request = urllib.request.Request(address, headers={'User-Agent': 'Mozilla/5.0 (compatible; note-collection/1.0)'})
        with urllib.request.urlopen(request, timeout=60) as r, open(path, 'wb') as f:
            size = int(r.headers.get('Content-Length') or 0)
            while True:
                part = r.read(1 << 20)
                if not part:
                    break
                f.write(part)
                done += len(part)
                if done - told > 5e6:
                    told = done
                    print(f'Downloading {name}: {done / 1e6:.0f} of {size / 1e6:.0f} MB', flush=True)
    with open(path, 'rb') as f:
        for part in iter(lambda: f.read(1 << 20), b''):
            h.update(part)
    if h.hexdigest() != right:
        path.unlink()
        raise OSError(f'{name} arrived damaged or was changed. Try again.')
    return path


def lakh(path):
    with tarfile.open(path) as tar:
        for m in tar:
            p = m.name.split('/')
            if m.isfile() and len(p) == 3 and p[2].lower().endswith('.mid') and m.size < 2_000_000:
                title = re.sub(r'\.\d+$', '', p[2][:-4])                    # "Title.2.mid" is another version
                yield p[1], title, '', 'lakh', 0, tar.extractfile(m).read()


def pdmx(path, table):
    csv.field_size_limit(10 ** 9)
    info = {}
    with open(table, encoding='utf-8', newline='') as f:
        for r in csv.DictReader(f):
            if r['subset:no_license_conflict'] == 'True' and r['mid'] not in ('', 'NA'):
                text = lambda k: '' if r[k] == 'NA' else r[k]
                more = ' '.join(x for x in (text('title'), text('subtitle'), text('composer_name')) if x)
                number = lambda k: float(r[k]) if re.fullmatch(r'[\d.]+', r[k]) else 0.0
                score = number('rating') * min(number('n_ratings'), 50) / 50 + min(number('n_views'), 1e5) / 1e5
                info[r['mid'].lstrip('./')] = (text('artist_name') or text('composer_name'), text('song_name') or text('title'), more, 'pdmx', round(score, 3))
    with tarfile.open(path) as tar:
        for m in tar:
            if m.name in info and m.size < 2_000_000:
                yield (*info[m.name], tar.extractfile(m).read())


def build(folder, target=NOTES):
    a, b, c = (fetch(name, folder) for name in FILES)
    temp = Path(target).with_suffix('.part')
    if temp.exists():
        temp.unlink()
    db = sqlite3.connect(temp)
    db.executescript('''PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
        CREATE TABLE song(id INTEGER PRIMARY KEY, artist TEXT, title TEXT, more TEXT, source TEXT, score REAL, midi BLOB);
        CREATE VIRTUAL TABLE words USING fts5(title, artist, more, content='');''')
    n = 0
    for source in (lakh(a), pdmx(b, c)):
        for artist, title, more, kind, score, midi in source:
            if midi[:4] != b'MThd':
                continue
            n += 1
            db.execute('INSERT INTO song VALUES(?,?,?,?,?,?,?)', (n, artist[:120], title[:160], more[:300], kind, score, zlib.compress(midi, 9)))
            db.execute('INSERT INTO words(rowid, title, artist, more) VALUES(?,?,?,?)', (n, plain(title), plain(artist), plain(more)))
            if n % 5000 == 0:
                print(f'Building the note collection: {n} songs', flush=True)
    db.execute("INSERT INTO words(words) VALUES('optimize')")
    db.commit()
    db.close()
    os.replace(temp, target)
    print(f'Finished: {n} songs in the note collection.', flush=True)


if __name__ == '__main__':
    try:
        if sys.argv[1:]:                        # a folder that has the three files already
            build(sys.argv[1])
        else:
            with tempfile.TemporaryDirectory(dir=HERE) as d:
                build(d)
    except (OSError, sqlite3.Error, tarfile.TarError) as e:
        sys.exit(f'The download stopped: {e}')
