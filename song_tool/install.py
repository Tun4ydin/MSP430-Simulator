#!/usr/bin/env python3
"""Installs what listen.py needs, once: python3 song_tool/install.py  (or the button on the Songs page)

About 1 GB, all of it inside song_tool/.venv. Delete that folder to remove it again.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
VENV = HERE / '.venv'
WINDOWS = os.name == 'nt'
PYTHON = VENV / ('Scripts/python.exe' if WINDOWS else 'bin/python')
READY = VENV / 'installed'                      # written at the very end


def run(*command, **env):
    print('>', *[str(c) for c in command], flush=True)
    subprocess.run([str(c) for c in command], check=True, env={**os.environ, **env})


def main():
    uv = shutil.which('uv') or shutil.which('uv', path=str(Path.home() / '.local/bin'))
    if not uv:                                  # uv brings the right Python version with it
        helper = HERE / '.uv'
        run(sys.executable, '-m', 'venv', helper)
        folder = helper / ('Scripts' if WINDOWS else 'bin')
        run(folder / ('python.exe' if WINDOWS else 'python'), '-m', 'pip', 'install', '--quiet', 'uv')
        uv = folder / ('uv.exe' if WINDOWS else 'uv')
    if VENV.exists():
        shutil.rmtree(VENV)
    run(uv, 'venv', '--python', '3.11', VENV)
    run(uv, 'pip', 'install', '--python', PYTHON, '-r', HERE / 'requirements.txt')
    run(uv, 'pip', 'install', '--python', PYTHON, '--no-deps', 'basic-pitch==0.4.0')
    run(PYTHON, HERE / 'listen.py', '--download')
    READY.write_text('ok\n')
    print('Finished. The Songs page can convert music files now.', flush=True)


if __name__ == '__main__':
    try:
        main()
    except (subprocess.CalledProcessError, OSError) as e:
        sys.exit(f'The installation stopped: {e}')
