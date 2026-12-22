#!/usr/bin/env python3
"""Cross-platform logic tests. Standard library only:   python3 tests/test_platform.py

These simulate Windows (and Linux / WSL) on whatever machine runs them: path building, tool lookup folders, the whisper
choice per machine, the CUDA library path, escaping. They do NOT prove the skill runs on Windows; only a real Windows machine does.
"""
import json
import ntpath
import os
import re
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
import setup  # noqa: E402
import skillenv  # noqa: E402

WIN_HOME = 'C:\\Users\\Pat Smith'
WIN_SKILL = WIN_HOME + '\\.claude\\skills\\video-edit'
WIN_ENV = {'LOCALAPPDATA': WIN_HOME + '\\AppData\\Local', 'ProgramFiles': 'C:\\Program Files'}


class Detect(unittest.TestCase):
    def test_os_names(self):
        self.assertEqual(skillenv.os_name('Darwin', '25.6.0', {}), ('macos', False))
        self.assertEqual(skillenv.os_name('Windows', '11', {}), ('windows', False))
        self.assertEqual(skillenv.os_name('Linux', '6.8.0-45-generic', {}), ('linux', False))

    def test_wsl_is_linux_flavor(self):
        self.assertEqual(skillenv.os_name('Linux', '5.15.153.1-microsoft-standard-WSL2', {}), ('linux', True))
        self.assertEqual(skillenv.os_name('Linux', '6.1.0', {'WSL_DISTRO_NAME': 'Ubuntu'}), ('linux', True))

    def test_git_bash_python_counts_as_windows(self):
        self.assertEqual(skillenv.os_name('MINGW64_NT-10.0-22631', '3.4.10', {})[0], 'windows')
        self.assertEqual(skillenv.os_name('MSYS_NT-10.0-19045', '3.4.10', {})[0], 'windows')

    def test_arch(self):
        for raw, want in (('arm64', 'arm64'), ('aarch64', 'arm64'), ('ARM64', 'arm64'), ('x86_64', 'x64'),
                          ('AMD64', 'x64'), ('i686', 'x86'), ('', 'unknown')):
            self.assertEqual(skillenv.norm_arch(raw), want)

    def test_x64_python_on_windows_arm_machine(self):
        env = {'PROCESSOR_IDENTIFIER': 'ARMv8 (64-bit) Family 8 Model 1 Revision 201, Qualcomm Technologies Inc'}
        self.assertEqual(skillenv.machine_arch('windows', 'x64', env), 'arm64')
        self.assertEqual(skillenv.machine_arch('windows', 'x64', {'PROCESSOR_IDENTIFIER': 'Intel64 Family 6'}), 'x64')

    def test_rosetta_python_on_apple_silicon(self):
        self.assertEqual(skillenv.machine_arch('macos', 'x64', {}, sysctl='1\n'), 'arm64')
        self.assertEqual(skillenv.machine_arch('macos', 'x64', {}, sysctl=''), 'x64')

    def test_labels(self):
        self.assertEqual(skillenv.os_label({'os': 'macos', 'arch': 'arm64', 'wsl': False}), 'macOS arm64 (Apple Silicon)')
        self.assertEqual(skillenv.os_label({'os': 'windows', 'arch': 'x64', 'wsl': False}), 'Windows x64')
        self.assertEqual(skillenv.os_label({'os': 'linux', 'arch': 'x64', 'wsl': True}), 'Linux (WSL on Windows) x64')


class Paths(unittest.TestCase):
    def test_venv_python_per_os(self):
        self.assertEqual(skillenv.venv_python(WIN_SKILL, 'windows'), WIN_SKILL + '\\.venv\\Scripts\\python.exe')
        self.assertEqual(skillenv.venv_python('/Users/pat/.claude/skills/video-edit', 'macos'),
                         '/Users/pat/.claude/skills/video-edit/.venv/bin/python')
        self.assertEqual(skillenv.venv_python('/home/pat/.claude/skills/video-edit', 'linux'),
                         '/home/pat/.claude/skills/video-edit/.venv/bin/python')

    def test_find_venv_python_takes_what_exists(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(skillenv.find_venv_python(d, 'windows'))
            scripts = os.path.join(d, '.venv', 'Scripts')
            os.makedirs(scripts)
            open(os.path.join(scripts, 'python.exe'), 'w').close()
            self.assertEqual(skillenv.find_venv_python(d, 'macos'), os.path.join(scripts, 'python.exe'))

    def test_shell_path_is_paste_safe(self):
        p = skillenv.shell_path(skillenv.venv_python(WIN_SKILL, 'windows'))
        self.assertEqual(p, 'C:/Users/Pat Smith/.claude/skills/video-edit/.venv/Scripts/python.exe')
        self.assertNotIn('\\', p)
        self.assertEqual(json.loads(json.dumps({'python': p}))['python'], p)   # no escaping surprises in the json
        self.assertEqual(skillenv.shell_path('/Users/pat/x'), '/Users/pat/x')
        self.assertIsNone(skillenv.shell_path(None))

    def test_path_arg_expands_tilde(self):
        self.assertEqual(skillenv.path_arg('~/reel-edits/x'), os.path.join(os.path.expanduser('~'), 'reel-edits', 'x'))
        self.assertFalse(skillenv.path_arg('~').startswith('~'))

    def test_safe_name(self):
        self.assertEqual(skillenv.safe_name('hook'), 'hook')
        self.assertEqual(skillenv.safe_name('cta: "follow"?'), 'cta___follow__')
        for ch in ':?*"<>|/\\':
            self.assertNotIn(ch, skillenv.safe_name(f'a{ch}b'))

    def test_concat_entry(self):
        self.assertEqual(skillenv.concat_entry('seg_0.mp4'), "file 'seg_0.mp4'\n")
        self.assertEqual(skillenv.concat_entry("it's.mp4"), "file 'it'\\''s.mp4'\n")
        self.assertNotIn('\\', skillenv.concat_entry('C:\\Users\\Pat\\work\\seg_0.mp4'))


class Tools(unittest.TestCase):
    def test_windows_fallback_dirs(self):
        dirs = skillenv.fallback_dirs('ffmpeg', 'windows', WIN_ENV, WIN_HOME)
        self.assertEqual(dirs[0], WIN_HOME + '\\AppData\\Local\\Microsoft\\WinGet\\Links')
        self.assertIn(WIN_HOME + '\\AppData\\Local\\Microsoft\\WinGet\\Packages\\Gyan.FFmpeg*\\*\\bin', dirs)
        self.assertFalse(any('/' in d for d in dirs))

    def test_posix_fallback_dirs(self):
        self.assertIn('/opt/homebrew/bin', skillenv.fallback_dirs('ffmpeg', 'macos', {}, '/Users/pat'))
        self.assertEqual(skillenv.fallback_dirs('ffmpeg', 'linux', {}, '/home/pat'), ['/usr/local/bin', '/usr/bin', '/snap/bin'])


class Whisper(unittest.TestCase):
    """The model follows the hardware. GPU transcription is Linux only: 'cuda' crashes Windows PCs that have an
    NVIDIA card but no CUDA toolkit (issue #1)."""

    def test_t4_gets_the_large_model(self):
        self.assertEqual(skillenv.whisper_choice('linux', 15360), {'device': 'cuda', 'model': 'large-v3', 'compute': 'float16'})

    def test_small_card_gets_turbo(self):
        self.assertEqual(skillenv.whisper_choice('linux', 6144)['model'], 'large-v3-turbo')

    def test_no_card_or_not_linux_is_cpu(self):
        cpu = {'device': 'cpu', 'model': 'small.en', 'compute': 'int8'}
        self.assertEqual(skillenv.whisper_choice('linux', None), cpu)
        self.assertEqual(skillenv.whisper_choice('windows', 24000), cpu)
        self.assertEqual(skillenv.whisper_choice('macos', None), cpu)

    def test_gpu_memory_is_read_from_nvidia_smi(self):
        self.assertEqual(skillenv.gpu_memory_mb(lambda: '15360\n'), 15360)
        self.assertEqual(skillenv.gpu_memory_mb(lambda: '15360\n24576\n'), 15360)
        self.assertIsNone(skillenv.gpu_memory_mb(lambda: 'NVIDIA-SMI has failed because it could not communicate\n'))

    def test_cuda_libs_go_first_on_the_loader_path_once(self):
        libs = ['/v/lib/python3.12/site-packages/nvidia/cublas/lib', '/v/lib/python3.12/site-packages/nvidia/cudnn/lib']
        env = skillenv.cuda_env({'LD_LIBRARY_PATH': '/usr/lib:' + libs[0], 'HOME': '/home/pat'}, libs)
        self.assertEqual(env['LD_LIBRARY_PATH'], ':'.join(libs + ['/usr/lib']))
        self.assertEqual(env[skillenv.BOOT_FLAG], '1')
        self.assertEqual(env['HOME'], '/home/pat')
        self.assertEqual(skillenv.cuda_env({}, libs)['LD_LIBRARY_PATH'], ':'.join(libs))

    def test_cuda_lib_dirs_are_found_in_a_venv(self):
        with tempfile.TemporaryDirectory() as v:
            want = [os.path.join(v, 'lib', 'python3.12', 'site-packages', 'nvidia', n, 'lib') for n in ('cublas', 'cudnn')]
            for d in want:
                os.makedirs(d)
            self.assertEqual(skillenv.cuda_lib_dirs(v), want)
            self.assertEqual(skillenv.cuda_lib_dirs(os.path.join(v, 'nothing')), [])

    def test_isolator_lookup_order(self):
        home, sk = '/home/pat', '/home/pat/.claude/skills/video-edit'
        old = os.path.join(home, 'voice-isolator-env', 'bin', 'voice-isolate')
        own = os.path.join(sk, '.venv-isolator', 'bin', 'voice-isolate')
        self.assertEqual(skillenv.isolator_tool({}, home, sk, exists=lambda p: p == old), old)
        self.assertEqual(skillenv.isolator_tool({}, home, sk, exists=lambda p: p in (old, own)), own)
        self.assertIsNone(skillenv.isolator_tool({}, home, sk, exists=lambda p: False))
        mine = os.path.join('/opt/iso', 'bin', 'voice-isolate')
        self.assertEqual(skillenv.isolator_tool({'VOICE_ISOLATOR_ENV': '/opt/iso'}, home, sk, exists=lambda p: p in (old, mine)), mine)


class Setup(unittest.TestCase):
    def test_fix_is_per_os(self):
        self.assertEqual(setup.fix('ffmpeg', 'macos'), 'brew install ffmpeg')
        self.assertEqual(setup.fix('ffmpeg', 'linux'), 'sudo apt install ffmpeg')
        self.assertTrue(setup.fix('ffmpeg', 'windows').startswith('winget install --id Gyan.FFmpeg -e'))
        self.assertTrue(setup.fix('python', 'windows').startswith('winget install --id Python.Python.3.12 -e'))
        self.assertIn('python3-venv', setup.fix('venv', 'linux'))

    def test_windows_fixes_say_restart_and_never_brew(self):
        for what in ('ffmpeg', 'python', 'venv'):
            f = setup.fix(what, 'windows')
            self.assertIn('reopen', f)
            self.assertNotIn('brew', f)
            self.assertNotIn('apt', f)

    def test_requirements_are_the_hotfix_pins(self):
        self.assertEqual(setup.REQUIREMENTS, ['faster-whisper==1.2.1', 'av>=11,<19'])

    def test_python_39_is_not_refused(self):
        self.assertEqual(skillenv.OLDEST_PY, (3, 9))   # system Python on many Macs; the old setup.sh accepted it

    def test_nothing_from_the_effects_build_is_left(self):
        for gone in ('check_node', 'check_sfx', 'SFX_NAMES'):
            self.assertFalse(hasattr(setup, gone))
        for gone in ('run_hyperframes', 'npx_command', 'cutout_provider'):
            self.assertFalse(hasattr(skillenv, gone))


class NoPosixOnlyCode(unittest.TestCase):
    """Guards against the Windows breaks this skill had: shell strings, POSIX temp paths, default-encoding files."""
    FILES = [os.path.join(ROOT, 'scripts', f) for f in sorted(os.listdir(os.path.join(ROOT, 'scripts'))) if f.endswith('.py')]

    def src(self, f):
        with open(f, encoding='utf-8') as fh:
            return fh.read()

    def test_no_shell_or_posix_paths(self):
        for f in self.FILES:
            s = self.src(f)
            for bad in ('shell=True', 'os.system(', '/dev/null', "'/tmp", '"/tmp', '.venv/bin/python'):
                self.assertFalse(bad in s, f'{bad!r} in {f}')

    def test_every_text_open_names_utf8(self):
        for f in self.FILES:
            for call in re.findall(r'(?<![\w.])open\(([^\n]*)', self.src(f)):
                if "'wb'" in call or "'rb'" in call:
                    continue
                self.assertTrue("encoding='utf-8'" in call, f'open() without utf-8 in {f}: open({call}')

    def test_no_subprocess_text_mode_with_locale_encoding(self):
        for f in self.FILES:
            self.assertFalse('text=True' in self.src(f), f'text=True (cp1252 on Windows) in {f}')

    def test_no_program_started_by_bare_name(self):
        """A bare name is not found right after an install on Windows; tools go through skillenv.tool()."""
        pat = re.compile(r'''(?:run|Popen|call|check_output)\(\s*\[\s*['"](ffmpeg|ffprobe|nvidia-smi|voice-isolate)['"]''')
        for f in self.FILES:
            m = pat.search(self.src(f))
            self.assertIsNone(m, f'{m.group(0) if m else ""} started by bare name in {f}')


if __name__ == '__main__':
    unittest.main(verbosity=1)
