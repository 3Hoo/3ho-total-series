import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import setup_uv as setup


class UvRuntimeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.target = self.root / 'new comfy'

    def test_builds_target_local_venv_with_matching_cuda_wheels(self):
        for system, backend, torch, vision, executable in (
            ('win32', 'cu130', '2.10.0', '0.25.0', 'Scripts/python.exe'),
            ('linux', 'cu130', '2.11.0', '0.26.0', 'bin/python'),
            ('linux', 'cu128', '2.11.0', '0.26.0', 'bin/python'),
        ):
            target = self.target / f'{system}-{backend}'
            with self.subTest(system=system, backend=backend), patch.object(sys, 'platform', system), \
                    patch.object(setup, 'run') as run, patch.object(setup, 'verify') as verify:
                setup.create(target, None, backend)
                commands = [args.args for args in run.call_args_list]
                self.assertTrue(all(cmd[0] == target for cmd in commands))
                self.assertIn((target, 'git', 'checkout', '--detach', setup.REVISION), commands)
                self.assertIn((target, 'uv', 'venv', '--seed', '--python', '3.13', '.venv'), commands)
                pip, = (cmd for cmd in commands if cmd[1:4] == ('uv', 'pip', 'install'))
                self.assertEqual(pip[4:8], ('--python', target / '.venv' / executable, '--torch-backend', backend))
                for pkg, version in (('torch', torch), ('torchvision', vision), ('torchaudio', torch)):
                    self.assertIn(f'{pkg}=={version}+{backend}', pip)
                verify.assert_called_once_with(target)
                self.assertEqual((target / '.total-comfy-uv').read_text(), 'ready')
                self.assertFalse((target / 'extra_model_paths.yaml').exists())

    def test_backend_follows_existing_runtime_then_driver(self):
        with patch.object(sys, 'platform', 'linux'), patch.object(setup.subprocess, 'check_output') as output:
            for driver, backend in (('570.133.20', 'cu128'), ('580.65.06', 'cu130'), ('595.79\n595.79', 'cu130')):
                output.return_value = driver + '\n'
                self.assertEqual(setup.select_backend(self.target), backend)
            python = setup.runtime_python(self.target)
            python.parent.mkdir(parents=True)
            python.touch()
            output.return_value = '12.8\n'
            self.assertEqual(setup.select_backend(self.target), 'cu128')
            self.assertEqual(output.call_args.args[0][0], python)
        with patch.object(sys, 'platform', 'win32'):
            self.assertEqual(setup.select_backend(self.root / 'new'), 'cu130')

    def test_existing_install_and_missing_model_root_are_not_modified(self):
        self.target.mkdir()
        with patch.object(setup, 'run') as run:
            with self.assertRaises(FileExistsError):
                setup.create(self.target, None, 'cu130')
            with self.assertRaises(ValueError):
                setup.create(self.root / 'clean', self.root / 'missing', 'cu130')
            run.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [self.target])
        self.assertEqual(list(self.target.iterdir()), [])

    def test_failed_check_does_not_select_incomplete_install(self):
        with patch.object(setup, 'run'), patch.object(setup, 'verify', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                setup.create(self.target, None, 'cu130')
        self.assertEqual((self.target / '.total-comfy-uv').read_text(), 'installing')

    def test_only_known_model_categories_are_registered(self):
        models = self.root / "artist's models #1"
        (models / 'custom_nodes').mkdir(parents=True)
        with patch.object(setup, 'run'), patch.object(setup, 'verify'):
            setup.create(self.target, models, 'cu130')
        lines = (self.target / 'extra_model_paths.yaml').read_text(encoding='utf-8').splitlines()
        self.assertEqual(json.loads(lines[1].split(': ', 1)[1]), models.resolve().as_posix())
        self.assertIn('  clip_vision: clip_vision', lines)
        self.assertFalse(any('custom_nodes' in line for line in lines))
        self.assertEqual(list(models.iterdir()), [models / 'custom_nodes'])

    @unittest.skipUnless(shutil.which('pwsh'), 'requires PowerShell 7')
    def test_local_venv_wins_and_incomplete_venv_never_writes_to_easy_install(self):
        resolver = Path(__file__).with_name('resolve_comfy_python.ps1')
        cmd = ['pwsh', '-NoProfile', '-NonInteractive', '-File', str(resolver), str(self.target)]
        self.target.mkdir()
        embedded = self.root / 'python_embeded' / 'python.exe'
        embedded.parent.mkdir()
        embedded.touch()
        self.assertEqual(Path(subprocess.check_output(cmd, text=True).strip()), embedded.resolve())
        local = setup.runtime_python(self.target)
        local.parent.mkdir(parents=True)
        local.touch()
        self.assertEqual(Path(subprocess.check_output(cmd, text=True).strip()), embedded.resolve())
        marker = self.target / '.total-comfy-uv'
        marker.write_text('installing')
        self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
        marker.write_text('ready')
        self.assertEqual(Path(subprocess.check_output(cmd, text=True).strip()), local.resolve())
        local.unlink()
        self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)


if __name__ == '__main__':
    unittest.main()
