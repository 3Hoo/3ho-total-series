"""Installer regression tests; temporary Git repos and fake Python, no package installs."""
import ast
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import install_cuda_wheels as cuda_wheels
import install_hairdeck as hairdeck
import install_skintokens as skin
import install_nvidia_vfx as vfx
import install_trellis2 as trellis

HERE = Path(__file__).parent
SOURCE = '''import os, shutil

def launch():
    args = [blender_cmd, "--background", "--python", bpy_server_path]

def rename():
    blender_cmd = shutil.which("blender") or "blender"
    cmd = [blender_cmd, "--background", "--factory-startup", "--python", temp_script, "--", input_file, output_file, format_type, convention]
'''


class NvidiaVfxRecipeTests(unittest.TestCase):
    def test_official_binary_wheels_target_current_python_and_propagate_failure(self):
        node = Path(tempfile.gettempdir()) / "test node"
        with patch.object(vfx.subprocess, "run") as run:
            vfx.install(node)
            run.assert_called_once_with([
                "uv", "pip", "install", "--python", sys.executable,
                "--only-binary", ":all:", "--index", "https://pypi.nvidia.com",
                "-r", str(node / "requirements.txt"),
            ], check=True)
            run.side_effect = subprocess.CalledProcessError(1, "uv")
            with self.assertRaises(subprocess.CalledProcessError):
                vfx.install(node)


class SkinTokensRecipeTests(unittest.TestCase):
    def test_numpy_override_is_narrow_and_fails_on_upstream_changes(self):
        self.assertEqual(skin.requirements_for_numpy2("torch>=2.0\nnumpy<2.0\nscipy\n"),
                         "torch>=2.0\nnumpy==2.3.2\nscipy\n")
        for text in ["numpy>=2", "numpy<2.0\nnumpy<2.0"]:
            with self.assertRaises(ValueError):
                skin.requirements_for_numpy2(text)

    def test_launch_patch_is_idempotent_and_preserves_both_paths(self):
        bootstrap = Path(tempfile.gettempdir()) / "test space" / "bootstrap.py"
        result = skin.patch_blender_launches(SOURCE, bootstrap)
        ast.parse(result)
        self.assertEqual(skin.patch_blender_launches(result, bootstrap), result)
        self.assertEqual(result.count('"--python-exit-code", "1"'), 2)
        self.assertEqual(result.count('"--factory-startup"'), 2)
        self.assertIn('SKINTOKENS_BLENDER_PATH', result)
        with self.assertRaises(ValueError):
            skin.patch_blender_launches(SOURCE.replace('bpy_server_path]', 'changed_path]'), bootstrap)

    def test_recipe_keeps_original_requirements_and_blender_install_untouched(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            node = root / "node"
            node.mkdir()
            (node / "nodes.py").write_text(SOURCE)
            (node / "requirements.txt").write_text("numpy<2.0\ntorch>=2.0\n")
            blender = root / "Blender/blender.exe"
            blender.parent.mkdir()
            blender.touch()
            python = blender.parent / "5.2/python/bin/python.exe"
            python.parent.mkdir(parents=True)
            python.touch()
            git_dir = node / ".git"
            git_dir.mkdir()
            with patch.object(skin.sys, "platform", "win32"), \
                 patch.dict(os.environ, {"SKINTOKENS_BLENDER_PATH": str(blender)}), \
                 patch.object(skin.shutil, "which", return_value="uv"), \
                 patch.object(skin.subprocess, "check_output", return_value=str(git_dir)), \
                 patch.object(skin.subprocess, "run") as run:
                skin.install(node)
            calls = [c.args[0] for c in run.call_args_list]
            self.assertEqual(len(calls), 4)
            self.assertIn("--target", calls[1])
            self.assertIn(str(python), calls[1])
            self.assertNotIn("install.py", str(calls))
            self.assertNotIn("flash_attn", str(calls))
            self.assertEqual((node / "requirements.txt").read_text(), "numpy<2.0\ntorch>=2.0\n")
            runtime = git_dir / "install_nodes_skintokens"
            self.assertIn("numpy==2.3.2", (runtime / "requirements-numpy2.txt").read_text())
            self.assertIn("numpy==2.5.4", calls[1])
            self.assertEqual((runtime / "nodes.py.before-install").read_text(), SOURCE)
            self.assertEqual(list(blender.parent.rglob("*.py")), [])


@unittest.skipUnless(shutil.which("pwsh") and shutil.which("git"), "pwsh and git required")
class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="install-nodes-test-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / "source"
        self.repo.mkdir()
        self.git(self.repo, "init", "-q", "-b", "main")
        self.git(self.repo, "config", "user.email", "test@example.invalid")
        self.git(self.repo, "config", "user.name", "Installer Test")
        (self.repo / "requirements.txt").write_text("fake-package\n")
        self.commit()
        self.comfy = self.root / "ComfyUI"
        self.comfy.mkdir()
        (self.comfy / "main.py").touch()
        self.list = self.root / "nodes.txt"
        self.list.write_text(f"{self.repo.as_uri()} -> example\n")
        self.script = HERE / "install_nodes.ps1"
        self.log = self.root / "python.log"
        self.fake = self.root / "python.ps1"
        self.fake.write_text('[IO.File]::AppendAllText($env:INSTALL_TEST_LOG, ($args -join "|") + "`n")\n'
                             'if (($args -join "|") -match "pip\\|check" -and $env:INSTALL_TEST_FAIL -eq "1") { exit 1 }\nexit 0\n')
        self.env = {**os.environ, "INSTALL_TEST_LOG": str(self.log), "INSTALL_TEST_FAIL": "0"}

    def git(self, repo, *args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()

    def commit(self):
        self.git(self.repo, "add", ".")
        self.git(self.repo, "commit", "-qm", "fixture")
        return self.git(self.repo, "rev-parse", "HEAD")

    def run_installer(self, *args):
        return subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-File", str(self.script),
                               "-ComfyUI", str(self.comfy), "-List", str(self.list), "-Python", str(self.fake), *args],
                              env=self.env, capture_output=True, encoding="utf-8", errors="replace", timeout=30)

    def test_only_uses_destination_names_and_dry_run_never_clones(self):
        self.list.write_text(
            f"{self.repo.as_uri()} -> first ! setup.py\n"
            f"{self.repo.as_uri()} -> second\n"
            f"{self.repo.as_uri()} -> excluded\n"
        )
        for selection in ("first,unknown", " , "):
            self.assertNotEqual(self.run_installer("-Only", selection).returncode, 0)
        preview = self.run_installer("-Only", "first,second", "-DryRun")
        self.assertEqual(preview.returncode, 0, preview.stdout + preview.stderr)
        self.assertIn("setup.py", preview.stdout)
        self.assertIn("second", preview.stdout)
        self.assertNotIn("excluded", preview.stdout)
        nodes = self.comfy / "custom_nodes"
        self.assertFalse(nodes.exists())
        self.assertFalse(self.log.exists())
        result = self.run_installer("-Only", "first,second")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual({d.name for d in nodes.iterdir()}, {"first", "second"})

    def test_force_reinstalls_but_only_update_moves_unpinned_repo(self):
        first = self.run_installer()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        clone = self.comfy / "custom_nodes/example"
        original = self.git(clone, "rev-parse", "HEAD")
        self.log.write_text("")
        self.assertEqual(self.run_installer().returncode, 0)
        self.assertNotIn("pip|install", self.log.read_text())
        (self.repo / "new.txt").write_text("new commit")
        new = self.commit()
        self.log.write_text("")
        forced = self.run_installer("-Force")
        self.assertEqual(forced.returncode, 0, forced.stdout + forced.stderr)
        self.assertEqual(self.git(clone, "rev-parse", "HEAD"), original)
        self.assertIn("pip|install", self.log.read_text())
        updated = self.run_installer("-Update")
        self.assertEqual(updated.returncode, 0, updated.stdout + updated.stderr)
        self.assertEqual(self.git(clone, "rev-parse", "HEAD"), new)

    def test_declared_installer_replaces_requirements_and_invalidates_old_stamp(self):
        self.assertEqual(self.run_installer().returncode, 0)
        self.env["OS"] = "Windows_NT"
        self.script = self.root / "install_nodes.ps1"
        shutil.copyfile(HERE / "install_nodes.ps1", self.script)
        recipe = self.root / "custom_recipe.py"
        recipe.write_text("# fixture recipe\n")
        self.list.write_text(f"{self.repo.as_uri()} -> example installer custom_recipe.py ! download.py --model\n")
        self.log.write_text("")
        result = self.run_installer()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        commands = self.log.read_text()
        self.assertIn("custom_recipe.py", commands)
        self.assertIn("download.py|--model", commands)
        self.assertNotIn("pip|install", commands)
        self.assertNotIn("\ninstall.py\n", "\n" + commands)
        stamp = self.comfy / "custom_nodes/example/.git/install_nodes_done"
        self.assertIn("installer:", stamp.read_text())
        self.log.write_text("")
        self.assertEqual(self.run_installer().returncode, 0)
        self.assertNotIn("custom_recipe.py", self.log.read_text())
        recipe.write_text(recipe.read_text() + "\n# recipe change\n")
        self.log.write_text("")
        self.assertEqual(self.run_installer().returncode, 0)
        self.assertIn("custom_recipe.py", self.log.read_text())

    def test_changed_bang_commands_invalidate_stamp_without_commit_change(self):
        self.assertEqual(self.run_installer().returncode, 0)
        self.list.write_text(f"{self.repo.as_uri()} -> example ! step_a.py\n")
        self.log.write_text("")
        res = self.run_installer()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("step_a.py", self.log.read_text())
        self.log.write_text("")
        self.assertEqual(self.run_installer().returncode, 0)
        self.assertNotIn("step_a.py", self.log.read_text())

    def test_update_does_not_move_pinned_repo(self):
        pinned = self.git(self.repo, "rev-parse", "HEAD")
        (self.repo / "later.txt").write_text("later")
        self.commit()
        self.list.write_text(f"{self.repo.as_uri()}@{pinned} -> example\n")
        result = self.run_installer("-Update", "-Force")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.git(self.comfy / "custom_nodes/example", "rev-parse", "HEAD"), pinned)

    def test_pip_check_failure_is_not_reported_as_success(self):
        self.env["INSTALL_TEST_FAIL"] = "1"
        result = self.run_installer()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Dependency conflicts remain", result.stdout + result.stderr)
        self.assertIn("pip|check", self.log.read_text())


class Trellis2RecipeTests(unittest.TestCase):
    def test_every_source_is_checked_out_by_nodes_txt(self):
        nodes = (HERE / "nodes.txt").read_text(encoding="utf-8")
        for source in trellis.SOURCES.values():
            self.assertIn(f"linux  -> ComfyUI-Trellis2/_build/{source.split('/')[0]}\n", nodes)

    def test_missing_cumesh_is_built_with_its_eigen_and_unblocks_o_voxel(self):
        with tempfile.TemporaryDirectory() as directory:
            node = Path(directory)
            source = node / "_build/CuMesh"
            (source / "Eigen").mkdir(parents=True)
            installed = {"nvdiffrast.torch", "flex_gemm"}
            builds = []

            def run(*args, env=None):
                if args[-1] == str(source):
                    installed.update({"cumesh", "o_voxel"})
                    builds.append(env)

            with patch.object(trellis.platform, "system", return_value="Linux"), \
                 patch.object(trellis, "wheel_dir", return_value=node / "wheels"), \
                 patch.object(trellis, "ensure"), \
                 patch.object(trellis, "import_error", side_effect=lambda m: "" if m in installed else "missing"), \
                 patch.dict(os.environ, {"CPATH": "cuda-include"}), \
                 patch.object(trellis, "run", side_effect=run) as calls:
                trellis.install(node)
            self.assertEqual(calls.call_count, 2)
            self.assertEqual(builds[0]["CPATH"], os.pathsep.join([str(source), "cuda-include"]))


    def test_wheel_for_another_cuda_falls_back_to_a_source_build(self):
        with tempfile.TemporaryDirectory() as directory:
            node = Path(directory)
            tag = f"cp{sys.version_info.major}{sys.version_info.minor}"
            (node / "wheels").mkdir()
            for module, folder, loads in (("cumesh", "CuMesh", True), ("cumesh", "CuMesh", False),
                                          ("nvdiffrast.torch", "nvdiffrast", False)):
                wheel = node / "wheels" / f"{module.split('.')[0]}-1.0-{tag}-{tag}-linux_x86_64.whl"
                wheel.touch()
                expected = [wheel] if loads else [wheel, node / "_build" / folder]
                # The package itself imports although its CUDA extension does not.
                installed = {"nvdiffrast", *trellis.SOURCES} - {module}
                steps = []

                def run(*args, env=None):
                    if "-r" not in args:
                        steps.append(Path(args[-1]))
                        if loads or args[-1] != str(wheel):
                            installed.add(module)

                with self.subTest(module=module, loads=loads), \
                     patch.object(trellis.platform, "system", return_value="Linux"), \
                     patch.object(trellis, "wheel_dir", return_value=wheel.parent), \
                     patch.object(trellis, "ensure"), \
                     patch.object(trellis, "import_error", side_effect=lambda m: "" if m in installed else "missing"), \
                     patch.object(trellis, "run", side_effect=run):
                    trellis.install(node)
                    self.assertEqual(steps, expected)


class CudaWheelTests(unittest.TestCase):
    def ensure(self, version, cuda, *modules, present=()):
        torch = type("torch", (), {"__version__": version, "version": type("version", (), {"cuda": cuda})})
        with patch.dict(sys.modules, {"torch": torch}), \
             patch.object(cuda_wheels.sys, "version_info", (3, 13, 0)), \
             patch.object(cuda_wheels, "find_spec", side_effect=lambda m: object() if m in present else None), \
             patch.object(cuda_wheels.subprocess, "run") as run:
            cuda_wheels.ensure(*modules)
        return [c.args[0] for c in run.call_args_list]

    def test_wheels_match_the_cuda_build_and_are_hash_pinned(self):
        for backend, cuda in (("cu130", "13.0"), ("cu128", "12.8")):
            calls = self.ensure(f"2.11.0+{backend}", cuda, "flash_attn", "spconv")
            urls = [arg for call in calls for arg in call if arg.startswith("https://")]
            self.assertEqual(len(urls), 3)
            for url in urls:
                self.assertIn(backend, url)
                self.assertRegex(url, r"cp313-cp313-.*#sha256=[0-9a-f]{64}$")

    def test_installed_builds_are_kept_and_unknown_stacks_fail(self):
        self.assertEqual(self.ensure("2.12.0+cu130", "13.0", "flash_attn", present={"flash_attn"}), [])
        with self.assertRaises(RuntimeError):
            self.ensure("2.12.0+cu130", "13.0", "flash_attn")


class HairDeckRecipeTests(unittest.TestCase):
    def test_install_only_installs_missing_packages_with_no_deps(self):
        node = Path(tempfile.gettempdir()) / "ComfyUI" / "custom_nodes" / "ComfyUI-HairDeck"
        with patch.object(hairdeck.importlib.util, "find_spec", side_effect=lambda name: None if name == "iopath" else object()), \
             patch.object(hairdeck.subprocess, "run") as run:
            hairdeck.install(node)
        calls = [c.args[0] for c in run.call_args_list]
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][-2:], ["--no-deps", "iopath"])
        self.assertIn(str(node / "HairDeck"), calls[1])


if __name__ == "__main__":
    unittest.main()
