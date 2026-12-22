#!/usr/bin/env python3
"""/video-edit first-run checks, for Linux (and WSL), macOS and Windows. Safe to re-run: it only reports and fills
in what is missing. Standard library only, because it runs before the skill's own Python environment exists.

Run it with whichever Python the machine has:   python3 setup.py   |   python setup.py   |   py -3 setup.py
  python3 setup.py --isolator     also installs the optional voice isolator into <skill>/.venv-isolator

  1. ffmpeg + ffprobe on PATH
  2. Python 3.10+ and a venv inside the skill with faster-whisper (transcription)
  3. Whisper's model and device for this machine: on Linux with an NVIDIA card the CUDA libraries are installed
     into the venv and tested, and a large model is chosen; everywhere else small.en on the CPU
  4. The voice isolator (optional: without it the edits keep the original audio)

Prints a STATUS line per item, each with the fix for THIS machine, then READY or NOT READY. Exit code 0 only when
everything needed is ready. Writes <skill>/.platform.json (os, arch, the venv Python, the whisper choice) so the
other scripts and SKILL.md read the right commands instead of detecting again. Nothing is sent anywhere.
"""
import datetime
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import skillenv  # noqa: E402

RESTART = 'then quit Claude Code completely, reopen it and run /video-edit again'


def fix(what, osn):
    """The one command (or link) that installs `what` on this OS."""
    table = {
        'ffmpeg': {'macos': 'brew install ffmpeg',
                   'linux': 'sudo apt install ffmpeg',
                   'windows': f'winget install --id Gyan.FFmpeg -e   ({RESTART})'},
        'python': {'macos': 'brew install python   (or the installer from https://python.org)',
                   'linux': 'sudo apt install python3 python3-venv',
                   'windows': f'winget install --id Python.Python.3.12 -e   ({RESTART})'},
        'venv': {'macos': 'brew install python',
                 'linux': 'sudo apt install python3-venv',
                 'windows': f'winget install --id Python.Python.3.12 -e   ({RESTART})'},
    }
    return table[what][osn]


def say(line):
    print(line, flush=True)


# ------------------------------------------------------------------ 1. ffmpeg
def check_ffmpeg(osn):
    found = {n: skillenv.find_tool(n, osn) for n in ('ffmpeg', 'ffprobe')}
    if all(p and on_path for p, on_path in found.values()):
        ff = found['ffmpeg'][0]
        try:
            ver = subprocess.run([ff, '-version'], **skillenv.TEXT, timeout=30).stdout.split()[2]
            enc = subprocess.run([ff, '-hide_banner', '-encoders'], **skillenv.TEXT, timeout=30).stdout
        except (OSError, IndexError, subprocess.SubprocessError):
            ver, enc = 'version unknown', 'libx264'
        lacking = [e for e in ('libx264',) if e not in enc]
        if lacking:   # cut-down builds: the edits are H.264
            say(f"STATUS ffmpeg INCOMPLETE ({ver} at {ff} has no {' / '.join(lacking)}) -> install a full build: {fix('ffmpeg', osn)}")
            return False, None, None
        say(f'STATUS ffmpeg OK ({ver})')
        return True, ff, found['ffprobe'][0]
    if all(p for p, _ in found.values()):
        where = os.path.dirname(found['ffmpeg'][0])
        if osn == 'windows':
            say(f'STATUS ffmpeg INSTALLED BUT NOT VISIBLE YET (found in {where}) -> this session started before it was '
                f'installed: quit Claude Code completely, reopen it and run /video-edit again')
        else:
            say(f'STATUS ffmpeg NOT ON PATH (found in {where}) -> add that folder to your PATH, then reopen Claude Code')
        return False, None, None
    say(f"STATUS ffmpeg MISSING -> {fix('ffmpeg', osn)}")
    return False, None, None


# ------------------------------------------------------------------ 2. python + venv
def base_python():
    """The interpreter to build the venv with: this one when it is 3.10+, otherwise a newer one on PATH, otherwise
    this one anyway when it is 3.9 (the old setup.sh used whatever `python3` was, and 3.9 still works)."""
    if sys.version_info[:2] >= skillenv.MIN_PY:
        return sys.executable, sys.version_info[:2]
    for minor in range(14, 9, -1):
        p = shutil.which(f'python3.{minor}')
        if p:
            return p, (3, minor)
    if sys.version_info[:2] >= skillenv.OLDEST_PY:
        return sys.executable, sys.version_info[:2]
    return None, sys.version_info[:2]


# Versions are pinned so a new upstream release cannot break installs (same pins as the setup.sh hotfix). PyAV 19
# (2026-09-29) removed the `metadata_errors` argument that faster-whisper 1.2.1 still passes, so every transcription
# crashed on fresh installs. A venv that already has PyAV 19 fails the self-test below and is repaired in place.
REQUIREMENTS = ['faster-whisper==1.2.1', 'av>=11,<19']
# imports alone did not catch the PyAV break: decode a tenth of a second of silence the way a transcription does
VENV_SELFTEST = r'''
import os, tempfile, wave
from faster_whisper.audio import decode_audio
d = tempfile.mkdtemp(); p = os.path.join(d, 't.wav')
w = wave.open(p, 'wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b'\0\0' * 1600); w.close()
try:
    decode_audio(p)
finally:
    os.remove(p); os.rmdir(d)
'''


def venv_ok(py):
    if not py or not os.path.isfile(py):
        return False
    try:
        return subprocess.run([py, '-c', VENV_SELFTEST], capture_output=True, timeout=300).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def tail(text, n=12):
    return '\n'.join('        ' + l for l in (text or '').strip().splitlines()[-n:])


def check_python(info):
    osn = info['os']
    py = skillenv.find_venv_python(skillenv.SKILL_DIR, osn)
    if venv_ok(py):
        say('STATUS python venv OK')
        return True, py
    base, ver = base_python()
    if not base:
        say(f"STATUS python MISSING or too old (this is {ver[0]}.{ver[1]}, need 3.10+) -> {fix('python', osn)}")
        return False, None
    if osn == 'windows' and info['python_arch'] == 'arm64':
        say('STATUS python venv CANNOT BE BUILT with this ARM64 Python (the transcription engine has no Windows ARM '
            f'build) -> install the x64 Python: winget install --id Python.Python.3.12 -e --architecture x64   ({RESTART})')
        return False, None
    venv = os.path.join(skillenv.SKILL_DIR, '.venv')
    if py:   # the venv is there but its packages are missing or broken: repair it in place
        say(f'STATUS python venv: repairing {venv} (faster-whisper, ~1 min)')
    else:
        say(f'STATUS python venv: creating {venv} (faster-whisper, ~1 min)')
        r = subprocess.run([base, '-m', 'venv', venv], **skillenv.TEXT)
        py = skillenv.find_venv_python(skillenv.SKILL_DIR, osn)
        if r.returncode != 0 or not py:
            say(f"STATUS python venv FAILED (could not create it) -> {fix('venv', osn)}")
            say(tail(r.stdout + r.stderr))
            return False, None
    # `python -m pip`, not the pip script: on Windows pip.exe cannot replace itself while it is running
    subprocess.run([py, '-m', 'pip', 'install', '-q', '--upgrade', 'pip'], **skillenv.TEXT)
    r = subprocess.run([py, '-m', 'pip', 'install', '-q'] + REQUIREMENTS, **skillenv.TEXT)
    if r.returncode == 0 and venv_ok(py):
        say('STATUS python venv OK')
        return True, py
    say('STATUS python venv FAILED (pip output below). If it says no matching version / failed building a wheel, this '
        f"Python ({ver[0]}.{ver[1]}) is too new or too old for the packages -> {fix('python', osn)}")
    say(tail(r.stdout + r.stderr))
    return False, py


# ------------------------------------------------------------------ 3. whisper: model and device
# cuDNN 9 + cuBLAS for CUDA 12 are what the transcription engine (CTranslate2 4.5+) loads on the GPU
CUDA_REQUIREMENTS = ['nvidia-cublas-cu12', 'nvidia-cudnn-cu12==9.*']
# a real GPU transcription of a second of silence with the smallest model: catches a missing library or driver
CUDA_SELFTEST = r"""
import os, tempfile, wave
from faster_whisper import WhisperModel
d = tempfile.mkdtemp(); p = os.path.join(d, 't.wav')
w = wave.open(p, 'wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b'\0\0' * 16000); w.close()
try:
    m = WhisperModel('tiny.en', device='cuda', compute_type='float16')
    list(m.transcribe(p, vad_filter=False)[0])
finally:
    os.remove(p); os.rmdir(d)
"""


def check_whisper(osn, py):
    gpu = skillenv.gpu_memory_mb() if osn == 'linux' else None
    choice = skillenv.whisper_choice(osn, gpu)
    if choice['device'] != 'cuda':
        why = 'no NVIDIA card found' if osn == 'linux' else 'GPU transcription is only set up on Linux'
        say(f"STATUS whisper OK ({choice['model']} on the CPU: {why})")
        return choice
    venv_root = os.path.dirname(os.path.dirname(py))
    if not skillenv.cuda_lib_dirs(venv_root):
        say('STATUS whisper: installing the CUDA libraries into the venv (~1 GB, one time)')
        r = subprocess.run([py, '-m', 'pip', 'install', '-q'] + CUDA_REQUIREMENTS, **skillenv.TEXT)
        if r.returncode != 0:
            say(tail(r.stdout + r.stderr))
    try:
        r = subprocess.run([py, '-c', CUDA_SELFTEST], env=skillenv.cuda_env(os.environ, skillenv.cuda_lib_dirs(venv_root)),
                           timeout=900, **skillenv.TEXT)
        ok, err = r.returncode == 0, r.stdout + r.stderr
    except (OSError, subprocess.SubprocessError) as e:
        ok, err = False, str(e)
    if ok:
        say(f"STATUS whisper OK ({choice['model']} on the GPU, {gpu} MiB; the model downloads on first use, ~3 GB)")
        return choice
    say(f"STATUS whisper GPU TEST FAILED -> using {skillenv.CPU_WHISPER['model']} on the CPU (slower, less accurate). "
        'Check the NVIDIA driver with nvidia-smi, then run this script again. Last lines of the error:')
    say(tail(err, 6))
    return dict(skillenv.CPU_WHISPER)


# ------------------------------------------------------------------ 4. voice isolator (optional)
ISOLATOR_PACKAGE = 'inworld-voice-isolation'


def check_isolator(osn, install):
    tool = skillenv.isolator_tool()
    if tool:
        say(f'STATUS voice isolator OK ({tool})')
        return tool
    if not install:
        say('STATUS voice isolator NOT INSTALLED -> optional: edits keep the original audio. To install it run this '
            'script again with --isolator')
        return None
    base = shutil.which('python3.12') or base_python()[0]   # 3.12 is what it was built and run with
    venv = os.path.join(skillenv.SKILL_DIR, '.venv-isolator')
    say(f'STATUS voice isolator: installing {ISOLATOR_PACKAGE} into {venv} (several minutes)')
    r = subprocess.run([base, '-m', 'venv', venv], **skillenv.TEXT) if base else None
    ipy = skillenv.find_venv_python(skillenv.SKILL_DIR, osn, '.venv-isolator') if r and r.returncode == 0 else None
    if ipy:
        subprocess.run([ipy, '-m', 'pip', 'install', '-q', '--upgrade', 'pip'], **skillenv.TEXT)
        r = subprocess.run([ipy, '-m', 'pip', 'install', '-q', ISOLATOR_PACKAGE], **skillenv.TEXT)
    tool = skillenv.isolator_tool()
    if tool:
        say(f'STATUS voice isolator OK ({tool})')
        return tool
    say('STATUS voice isolator FAILED TO INSTALL -> optional: edits keep the original audio. pip output:')
    say(tail((r.stdout + r.stderr) if r else 'no Python found to build it with'))
    return None


# ------------------------------------------------------------------ main
def main():
    skillenv.utf8_stdio()
    info = skillenv.detect()
    osn = info['os']
    say(f'STATUS system {skillenv.os_label(info)}')

    ff_ok, ffmpeg, ffprobe = check_ffmpeg(osn)
    py_ok, py = check_python(info)
    whisper = check_whisper(osn, py) if py_ok else None
    isolator = check_isolator(osn, '--isolator' in sys.argv[1:])
    ready = ff_ok and py_ok

    sp = skillenv.shell_path
    record = {
        'schema': skillenv.SCHEMA,
        'ready': ready,
        'checked': datetime.date.today().isoformat(),
        'os': osn, 'wsl': info['wsl'], 'arch': info['arch'], 'python_arch': info['python_arch'],
        'skill_dir': sp(skillenv.SKILL_DIR),
        'python': sp(py) if py_ok else None,                       # PY in SKILL.md
        'ffmpeg': sp(ffmpeg), 'ffprobe': sp(ffprobe),
        'whisper': whisper,                                        # {'device', 'model', 'compute'}
        'isolator': sp(isolator),
    }
    with open(skillenv.PLATFORM_FILE, 'w', encoding='utf-8') as f:
        json.dump(record, f, indent=1)
        f.write('\n')
    say('READY' if ready else 'NOT READY')
    return 0 if ready else 1


if __name__ == '__main__':
    sys.exit(main())
