#!/usr/bin/env python3
"""Shared machine helpers for /video-edit (macOS, Linux, WSL, Windows). Standard library only: setup.py imports
this before the venv exists. Nothing here talks to the network; detection is local.

What lives here:
  detect()            which OS / CPU this is
  venv_python()       where the skill's Python lives (.venv/bin on macOS / Linux, .venv\\Scripts on Windows)
  find_tool()         ffmpeg / ffprobe, on PATH or in the usual install folders
  load()              reads <skill>/.platform.json, written by setup.py, so nothing is detected twice
  whisper_choice()    which Whisper model fits this machine (large-v3 on an NVIDIA card, small.en on a CPU)
  boot_cuda()         re-runs a script once with the venv's CUDA libraries on the loader path (Linux + NVIDIA)
  load_whisper(), transcribe_words()   the one way every script transcribes
  find_clips()        raw clips of a folder and where their edits go (Edits/ mirrors the source folders)
  path_arg(), utf8_stdio(), concat_entry(), safe_name()   small things every script needs on Windows
"""
import glob
import json
import ntpath
import os
import platform
import posixpath
import re
import shutil
import subprocess
import sys

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLATFORM_FILE = os.path.join(SKILL_DIR, '.platform.json')
MIN_PY = (3, 10)      # what the README asks for
OLDEST_PY = (3, 9)    # what the pinned packages still install on (the system Python of many Macs); never refused
SCHEMA = 2
# subprocess.run(..., **TEXT): capture output as UTF-8 text. Plain text mode decodes with the Windows code page
# (cp1252) and crashes on ffmpeg printing a file name like "Angel" with an accented A.
TEXT = {'capture_output': True, 'encoding': 'utf-8', 'errors': 'replace'}


# ------------------------------------------------------------------ what machine is this
def os_name(system=None, release=None, environ=None):
    """-> ('macos' | 'linux' | 'windows', is_wsl). Arguments exist so tests can simulate other machines."""
    system = platform.system() if system is None else system
    release = platform.release() if release is None else release
    environ = os.environ if environ is None else environ
    s = system.lower()
    if s == 'darwin':
        return 'macos', False
    if s == 'windows' or s.startswith(('msys', 'mingw', 'cygwin')):
        return 'windows', False
    wsl = 'microsoft' in release.lower() or bool(environ.get('WSL_DISTRO_NAME') or environ.get('WSL_INTEROP'))
    return 'linux', wsl


def norm_arch(machine):
    m = (machine or '').lower()
    if m in ('arm64', 'aarch64', 'armv8', 'armv8l'):
        return 'arm64'
    if m in ('x86_64', 'amd64', 'x64'):
        return 'x64'
    if m in ('i386', 'i686', 'x86'):
        return 'x86'
    return m or 'unknown'


def machine_arch(osn, python_arch, environ=None, sysctl=None):
    """CPU of the machine, which can differ from the Python build (Rosetta, x64 Python on Windows ARM)."""
    environ = os.environ if environ is None else environ
    if osn == 'windows':
        ident = (environ.get('PROCESSOR_ARCHITEW6432') or '') + ' ' + (environ.get('PROCESSOR_IDENTIFIER') or '')
        if 'arm' in ident.lower():
            return 'arm64'
    if osn == 'macos' and python_arch != 'arm64':
        if sysctl is None:
            try:
                sysctl = subprocess.run(['sysctl', '-n', 'hw.optional.arm64'], **TEXT).stdout
            except OSError:
                sysctl = ''
        if sysctl.strip() == '1':
            return 'arm64'
    return python_arch


def detect():
    osn, wsl = os_name()
    py_arch = norm_arch(platform.machine())
    return {'os': osn, 'wsl': wsl, 'arch': machine_arch(osn, py_arch), 'python_arch': py_arch}


def os_label(info):
    name = {'macos': 'macOS', 'linux': 'Linux', 'windows': 'Windows'}[info['os']]
    if info.get('wsl'):
        name = 'Linux (WSL on Windows)'
    chip = {('macos', 'arm64'): ' (Apple Silicon)', ('macos', 'x64'): ' (Intel)'}.get((info['os'], info['arch']), '')
    return f"{name} {info['arch']}{chip}"


# ------------------------------------------------------------------ paths
def _pm(osn):
    return ntpath if osn == 'windows' else posixpath


def venv_python(skill_dir, osn):
    pm = _pm(osn)
    if osn == 'windows':
        return pm.join(skill_dir, '.venv', 'Scripts', 'python.exe')
    return pm.join(skill_dir, '.venv', 'bin', 'python')


def find_venv_python(skill_dir=SKILL_DIR, osn=None, name='.venv'):
    """The venv interpreter that actually exists (a few Windows Pythons use bin/ instead of Scripts/)."""
    osn = osn or os_name()[0]
    cands = [os.path.join(skill_dir, name, 'Scripts', 'python.exe') if osn == 'windows' else os.path.join(skill_dir, name, 'bin', 'python'),
             os.path.join(skill_dir, name, 'Scripts', 'python.exe'),
             os.path.join(skill_dir, name, 'bin', 'python'),
             os.path.join(skill_dir, name, 'bin', 'python.exe')]
    return next((c for c in cands if os.path.isfile(c)), None)


def shell_path(p):
    """A path that can be pasted, in double quotes, into bash, zsh, Git Bash and PowerShell alike: forward slashes
    (Windows accepts them; backslashes are escape characters in bash)."""
    return p.replace('\\', '/') if p else p


def path_arg(p):
    """A path typed on a command line. PowerShell does not expand ~ for programs, so do it here."""
    return os.path.normpath(os.path.expanduser(p))


def safe_name(s):
    """File-name-safe version of an id (Windows forbids : ? * " < > | in names)."""
    return re.sub(r'[^A-Za-z0-9_.-]', '_', str(s))


def concat_entry(name):
    """One line of an ffmpeg concat list. Forward slashes only (a backslash is an escape character in that file)
    and a quote inside the name closed, escaped and reopened."""
    return "file '" + name.replace('\\', '/').replace("'", "'\\''") + "'\n"


def utf8_stdio():
    """Windows pipes default to cp1252: printing a transcript with a curly quote or a music note would crash."""
    for st in (sys.stdout, sys.stderr):
        try:
            st.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass


# ------------------------------------------------------------------ tools
def _exe(name, osn):
    return name + '.exe' if osn == 'windows' else name


def fallback_dirs(name, osn, environ=None, home=None):
    """Usual install folders, for a tool that is installed but not on this session's PATH (typical right after an
    install on Windows: the running app keeps the old PATH until it is restarted)."""
    environ = os.environ if environ is None else environ
    home = home or os.path.expanduser('~')
    pm = _pm(osn)
    if osn == 'windows':
        local = environ.get('LOCALAPPDATA') or pm.join(home, 'AppData', 'Local')
        pf = environ.get('ProgramFiles') or 'C:\\Program Files'
        dirs = [pm.join(local, 'Microsoft', 'WinGet', 'Links')]
        if name in ('ffmpeg', 'ffprobe'):
            dirs += [pm.join(local, 'Microsoft', 'WinGet', 'Packages', 'Gyan.FFmpeg*', '*', 'bin'),
                     'C:\\ffmpeg\\bin', pm.join(pf, 'ffmpeg', 'bin')]
        dirs += [pm.join(home, 'scoop', 'shims'), 'C:\\ProgramData\\chocolatey\\bin']
        return dirs
    dirs = ['/opt/homebrew/bin', '/usr/local/bin'] if osn == 'macos' else ['/usr/local/bin', '/usr/bin', '/snap/bin']
    return dirs


def find_tool(name, osn=None):
    """-> (absolute path or None, on_path). PATH first, then the usual install folders."""
    osn = osn or os_name()[0]
    p = shutil.which(name)
    if p:
        return os.path.abspath(p), True
    for pat in fallback_dirs(name, osn):
        for d in sorted(glob.glob(pat), reverse=True):
            cand = os.path.join(d, _exe(name, osn))
            if os.path.isfile(cand):
                return cand, False
    return None, False


# ------------------------------------------------------------------ .platform.json
def load():
    """The machine record written by setup.py, or {} when it is missing, unreadable or from another machine
    (a skill folder copied from a Mac to a PC must not reuse the Mac's paths)."""
    try:
        with open(PLATFORM_FILE, encoding='utf-8') as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(rec, dict) or rec.get('schema') != SCHEMA or rec.get('os') != os_name()[0]:
        return {}
    return rec


def tool(name):
    """Absolute path of ffmpeg / ffprobe: the one setup.py recorded if it still exists, else found again, else the
    bare name (so the error names the missing program)."""
    rec = load().get(name)
    if rec and os.path.isfile(rec):
        return os.path.normpath(rec)
    return find_tool(name)[0] or name


# ------------------------------------------------------------------ whisper: model and device for this machine
CPU_WHISPER = {'device': 'cpu', 'model': 'small.en', 'compute': 'int8'}
BOOT_FLAG = '_VIDEO_EDIT_BOOTED'


def gpu_memory_mb(run=None):
    """Memory of the first NVIDIA card in MiB, or None when there is no card or no driver."""
    smi = shutil.which('nvidia-smi')
    if not smi and run is None:
        return None
    try:
        out = (run or (lambda: subprocess.run([smi, '--query-gpu=memory.total', '--format=csv,noheader,nounits'],
                                              timeout=30, **TEXT).stdout))()
        return int(out.strip().splitlines()[0].strip())
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def whisper_choice(osn, gpu_mb):
    """The Whisper model for this hardware. GPU transcription is only set up on Linux (the EC2 target): Windows PCs
    with an NVIDIA card crash on 'cuda' unless the CUDA toolkit is installed, and Macs have no CUDA.
      NVIDIA with 8 GB or more (a T4 has 16)  large-v3: the most accurate, needs about 5 GB
      NVIDIA with less                        large-v3-turbo: close in accuracy, about half the memory
      anything else                           small.en on the CPU: larger models are too slow there"""
    if osn == 'linux' and gpu_mb:
        return {'device': 'cuda', 'model': 'large-v3' if gpu_mb >= 8000 else 'large-v3-turbo', 'compute': 'float16'}
    return dict(CPU_WHISPER)


def cuda_lib_dirs(venv_root):
    """The lib folders of the pip-installed NVIDIA packages (cuBLAS, cuDNN) inside a venv."""
    return sorted(glob.glob(os.path.join(venv_root, 'lib', 'python3*', 'site-packages', 'nvidia', '*', 'lib')))


def cuda_env(environ, libs):
    """Environment with those folders first on LD_LIBRARY_PATH, marked so the re-run happens only once."""
    env = dict(environ)
    old = [p for p in env.get('LD_LIBRARY_PATH', '').split(':') if p]
    env['LD_LIBRARY_PATH'] = ':'.join(list(libs) + [p for p in old if p not in libs])
    env[BOOT_FLAG] = '1'
    return env


def whisper_settings():
    rec = load().get('whisper')
    return rec if isinstance(rec, dict) and rec.get('model') else dict(CPU_WHISPER)


def boot_cuda():
    """Call first thing in a script that transcribes. The loader reads LD_LIBRARY_PATH when the process starts, so
    on a CUDA machine the script is started again, once, with the venv's NVIDIA libraries on it."""
    if whisper_settings().get('device') != 'cuda' or os.environ.get(BOOT_FLAG):
        return
    libs = cuda_lib_dirs(sys.prefix)
    if libs:
        os.execve(sys.executable, [sys.executable] + sys.argv, cuda_env(os.environ, libs))


def load_whisper(model=None):
    """-> (WhisperModel, model name, device). `model` overrides the recorded choice. A CUDA load that fails falls
    back to the CPU model and says so."""
    from faster_whisper import WhisperModel
    cfg = whisper_settings()
    if cfg.get('device') == 'cuda':
        name = model or cfg['model']
        try:
            return WhisperModel(name, device='cuda', compute_type=cfg.get('compute', 'float16')), name, 'cuda'
        except Exception as e:   # missing driver or library, out of memory
            print(f'whisper: could not load {name} on the GPU ({e}); using the CPU instead', flush=True)
            name = CPU_WHISPER['model']
    else:
        name = model or cfg['model']
    # device='cpu', never 'auto': 'auto' picks CUDA on any PC with an NVIDIA card and dies with
    # "Library cublas64_12.dll is not found" unless the CUDA toolkit happens to be installed
    return WhisperModel(name, device='cpu', compute_type='int8'), name, 'cpu'


def transcribe_words(model, name, wav, prompt=None):
    """-> (segments [(start, end, text)], words [{'text', 'start', 'end'}]). No VAD: it would drop the quiet voice."""
    kw = {} if name.endswith('.en') else {'language': 'en'}
    segs, _ = model.transcribe(wav, word_timestamps=True, vad_filter=False, condition_on_previous_text=False,
                               initial_prompt=prompt, **kw)
    lines, words = [], []
    for s in segs:
        lines.append((s.start, s.end, s.text.strip()))
        for w in s.words or []:
            t = w.word.strip()
            if t:
                words.append({'text': t, 'start': round(w.start, 3), 'end': round(w.end, 3)})
    return lines, words


# ------------------------------------------------------------------ voice isolator (optional)
def isolator_tool(environ=None, home=None, skill_dir=SKILL_DIR, exists=os.path.isfile):
    """The voice-isolate program: the skill's own .venv-isolator first, then $VOICE_ISOLATOR_ENV, then
    ~/voice-isolator-env (where the old coach skill kept it). None when it is not installed."""
    environ = os.environ if environ is None else environ
    home = home or os.path.expanduser('~')
    envs = [os.path.join(skill_dir, '.venv-isolator')]
    if environ.get('VOICE_ISOLATOR_ENV'):
        envs.append(os.path.expanduser(environ['VOICE_ISOLATOR_ENV']))
    envs.append(os.path.join(home, 'voice-isolator-env'))
    for e in envs:
        for rel in (('bin', 'voice-isolate'), ('Scripts', 'voice-isolate.exe')):
            cand = os.path.join(e, *rel)
            if exists(cand):
                return cand
    return None


# ------------------------------------------------------------------ clips and where their edits go
VIDEO_EXT = ('.mp4', '.mov', '.m4v')
EDIT_SUFFIX = ' - Edit'


def is_edits_dir(name):
    """Folders that hold finished work, never raw clips: "Edits", "Final Edits"."""
    n = name.lower()
    return n == 'edits' or n.endswith(' edits')


def edits_root(first_input, edits=None):
    """Where edits go: --edits when given, else an "Edits" folder beside the folder given (beside a clip's folder
    when single clips are given)."""
    if edits:
        return os.path.abspath(path_arg(edits))
    p = os.path.abspath(first_input)
    if not os.path.isdir(p):
        p = os.path.dirname(p)
    return os.path.join(os.path.dirname(p), 'Edits')


def out_dir_for(clip, edits):
    """Edits/ mirrors the source folders: Lana/week8/day1.mov with Lana/Edits -> Lana/Edits/week8. A clip that does
    not sit under the Edits folder's parent keeps just its own folder name."""
    d = os.path.dirname(os.path.abspath(clip))
    try:
        rel = os.path.relpath(d, os.path.dirname(edits))
    except ValueError:   # another drive on Windows
        rel = '..'
    if rel == '.':
        return edits
    if rel.split(os.sep)[0] == '..':
        rel = os.path.basename(d)
    return os.path.join(edits, rel)


def find_clips(inputs, edits=None):
    """-> (edits root, [{'clip', 'out_dir', 'work', 'edit'}]) for every raw clip in the given folders (searched
    through all subfolders) and files. Skipped: hidden files, finished edits, and any Edits folder."""
    inputs = [os.path.abspath(path_arg(p)) for p in inputs]
    root = edits_root(inputs[0], edits)
    files = []
    for p in inputs:
        if os.path.isdir(p):
            for d, subs, names in os.walk(p):
                subs[:] = sorted(s for s in subs if not s.startswith('.') and not is_edits_dir(s)
                                 and os.path.abspath(os.path.join(d, s)) != root and s != 'work')
                files += [os.path.join(d, n) for n in sorted(names)]
        elif os.path.isfile(p):
            files.append(p)
        else:
            raise SystemExit(f"Can't find {p}")
    out, seen = [], set()
    for f in dict.fromkeys(files):
        name = os.path.basename(f)
        stem, ext = os.path.splitext(name)
        if name.startswith('.') or ext.lower() not in VIDEO_EXT or stem.endswith(EDIT_SUFFIX):
            continue
        od = out_dir_for(f, root)
        key = stem if (od, stem.lower()) not in seen else name   # day1.mov and day1.mp4 in one folder
        seen.add((od, stem.lower()))
        out.append({'clip': f, 'out_dir': od, 'work': os.path.join(od, 'work', key),
                    'edit': os.path.join(od, key + EDIT_SUFFIX + '.mp4')})
    return root, out


def find_work(inputs, marker):
    """Work folders (Edits/.../work/<clip>) under the given paths that contain the file `marker`. An input may be an
    Edits folder, a work folder, or the marker file itself."""
    found = []
    for p in (os.path.abspath(path_arg(x)) for x in inputs):
        if os.path.isfile(p):
            found.append(os.path.dirname(p))
        elif os.path.isdir(p):
            for d, subs, names in os.walk(p):
                subs.sort()
                if marker in names:
                    found.append(d)
        else:
            raise SystemExit(f"Can't find {p}")
    return list(dict.fromkeys(found))


def work_for_clip(clip, near_work):
    """The work folder that ingest.py made for another raw clip: looked for beside `near_work` first, then anywhere
    under the same Edits folder. None when that clip was never ingested."""
    want = os.path.normcase(os.path.abspath(clip))

    def is_it(d):
        src = read_json(os.path.join(d, 'source.json'), {}) or {}
        return bool(src.get('clip')) and os.path.normcase(os.path.abspath(src['clip'])) == want

    beside = os.path.dirname(os.path.abspath(near_work))
    try:
        for name in sorted(os.listdir(beside)):
            if is_it(os.path.join(beside, name)):
                return os.path.join(beside, name)
    except OSError:
        return None
    top = beside
    while not is_edits_dir(os.path.basename(top)):
        up = os.path.dirname(top)
        if up == top:
            return None
        top = up
    for d, subs, names in os.walk(top):
        subs.sort()
        if 'source.json' in names and is_it(d):
            return d
    return None


def read_json(path, default=None):
    try:
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, indent=1)
        fh.write('\n')
