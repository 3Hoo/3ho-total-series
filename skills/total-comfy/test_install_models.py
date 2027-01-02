"""Tests for install_models.ps1 -Delete behavior in isolated temporary directories."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import install_hairdeck_models as hairdeck_models

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "install_models.ps1"


def run_install_models(comfy_dir: Path, models_txt: Path, *extra_args: str, models_dir: Path | None = None):
    cmd = [
        "pwsh",
        "-NoProfile",
        "-File",
        str(SCRIPT),
        "-ComfyUI",
        str(comfy_dir),
        "-List",
        str(models_txt),
    ]
    if models_dir is not None:
        cmd += ["-ModelsDir", str(models_dir)]
    cmd += list(extra_args)
    return subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", check=False)


def write_file(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


class InstallModelsDeleteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.comfy = self.root / "ComfyUI"
        self.comfy.mkdir()
        (self.comfy / "main.py").write_text("# stub\n", encoding="utf-8")

    def test_only_preserves_shared_paths_across_incremental_installs(self):
        store = self.root / "shared"
        catalog = self.root / "models.txt"
        catalog.write_text(
            "[first]\nhttps://example.invalid/a vae/a\n"
            "[second]\nhttps://example.invalid/b clip/b\n"
            "[third]\nhttps://example.invalid/c vae/a\n"
            "[unrelated]\ninstaller missing.py\n"
        )
        write_file(store / "vae/a")
        write_file(store / "clip/b")
        yaml = self.comfy / "extra_model_paths.yaml"
        yaml.write_text("other:\n  base_path: other\n")
        for group in ("first", "second", "second"):
            result = run_install_models(self.comfy, catalog, "-Only", group, models_dir=store)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        config = yaml.read_text()
        for line in ("  base_path: other", "  vae: vae", "  clip: clip"):
            self.assertEqual(config.count(line), 1)
        preview = run_install_models(self.comfy, catalog, "-Only", "first,third", "-DryRun", models_dir=store)
        self.assertEqual(preview.returncode, 0, preview.stdout + preview.stderr)
        self.assertIn("first,third", preview.stdout)
        self.assertNotIn("clip/b", preview.stdout)
        other = self.root / "other"
        rejected = run_install_models(self.comfy, catalog, "-Only", "first", models_dir=other)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertFalse(other.exists())
        self.assertEqual(yaml.read_text(), config)

    def test_only_rejects_unsafe_or_unknown_selections_without_writes(self):
        catalog = self.root / "models.txt"
        catalog.write_text("[first]\nkeep one\n[second]\nkeep two\n")
        store = self.root / "shared"
        for args in (("first", "-Delete"), ("first", "-Skip", "second"), ("first,unknown",), (",",)):
            result = run_install_models(self.comfy, catalog, "-Only", *args, models_dir=store)
            self.assertNotEqual(result.returncode, 0, args)
        preview = run_install_models(self.comfy, catalog, "-Only", "first", "-DryRun", models_dir=store)
        self.assertEqual(preview.returncode, 0, preview.stdout + preview.stderr)
        self.assertFalse(store.exists())
        self.assertFalse((self.comfy / "extra_model_paths.yaml").exists())

    def test_delete_dry_run_reports_unlisted_and_commented_without_removing(self):
        models_dir = self.comfy / "models"
        models_txt = self.root / "models.txt"
        models_txt.write_text(
            "\n".join(
                [
                    "[core]",
                    "https://example.invalid/a.safetensors  diffusion_models/a.safetensors",
                    "https://example.invalid/b.safetensors  vae/b.safetensors",
                    "# https://example.invalid/old.safetensors  diffusion_models/old.safetensors",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        keep_a = write_file(models_dir / "diffusion_models/a.safetensors", b"a" * 1024)
        keep_b = write_file(models_dir / "vae/b.safetensors", b"b" * 1024)
        keep_part = write_file(models_dir / "vae/b.safetensors.part", b"p" * 64)
        keep_placeholder = write_file(models_dir / "checkpoints/put_checkpoints_here", b"")
        commented = write_file(models_dir / "diffusion_models/old.safetensors", b"o" * 2048)
        unlisted = write_file(models_dir / "loras/extra.safetensors", b"e" * 4096)

        res = run_install_models(self.comfy, models_txt, "-Delete", "-DryRun")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("Status", res.stdout)
        self.assertIn("exists", res.stdout)
        self.assertIn("diffusion_models/old.safetensors", res.stdout)
        self.assertIn("loras/extra.safetensors", res.stdout)
        self.assertIn("to delete", res.stdout)
        for f in (keep_a, keep_b, keep_part, keep_placeholder, commented, unlisted):
            self.assertTrue(f.exists(), f"DryRun removed {f}")

    def test_delete_removes_unlisted_commented_and_skipped_and_prunes_empty_dirs(self):
        models_dir = self.comfy / "models"
        models_txt = self.root / "models.txt"
        models_txt.write_text(
            "\n".join(
                [
                    "[core]",
                    "https://example.invalid/a.safetensors  diffusion_models/a.safetensors",
                    "https://example.invalid/shared.safetensors  vae/shared.safetensors",
                    "# https://example.invalid/old.safetensors  diffusion_models/old.safetensors",
                    "[opt]",
                    "https://example.invalid/shared.safetensors  vae/shared.safetensors",
                    "https://example.invalid/opt_only.safetensors  loras/opt/opt_only.safetensors",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        keep_a = write_file(models_dir / "diffusion_models/a.safetensors", b"a" * 512)
        keep_shared = write_file(models_dir / "vae/shared.safetensors", b"s" * 512)
        keep_part = write_file(models_dir / "diffusion_models/a.safetensors.part", b"p" * 64)
        keep_placeholder = write_file(models_dir / "checkpoints/put_checkpoints_here", b"")
        keep_gitkeep = write_file(models_dir / "embeddings/.gitkeep", b"")
        del_commented = write_file(models_dir / "diffusion_models/old.safetensors", b"o" * 512)
        del_skipped = write_file(models_dir / "loras/opt/opt_only.safetensors", b"x" * 512)
        del_unlisted = write_file(models_dir / "unused_dir/nested/stale.safetensors", b"u" * 512)

        res = run_install_models(self.comfy, models_txt, "-Delete", "-Skip", "opt")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        for f in (keep_a, keep_shared, keep_part, keep_placeholder, keep_gitkeep):
            self.assertTrue(f.exists(), f"Expected to keep {f}")
        for f in (del_commented, del_skipped, del_unlisted):
            self.assertFalse(f.exists(), f"Expected to delete {f}")
        self.assertFalse((models_dir / "loras").exists(), "Empty skipped dirs should be pruned")
        self.assertFalse((models_dir / "unused_dir").exists(), "Empty unlisted dirs should be pruned")

    def test_delete_with_separate_models_dir_leaves_comfy_models_untouched(self):
        comfy_models = self.comfy / "models"
        ext_models = self.root / "shared_models"
        models_txt = self.root / "models.txt"
        models_txt.write_text(
            "[core]\nhttps://example.invalid/a.safetensors  diffusion_models/a.safetensors\n",
            encoding="utf-8",
        )
        keep_ext = write_file(ext_models / "diffusion_models/a.safetensors", b"a" * 256)
        del_ext = write_file(ext_models / "diffusion_models/stale.safetensors", b"s" * 256)
        comfy_unlisted = write_file(comfy_models / "checkpoints/local_custom.safetensors", b"c" * 256)

        res = run_install_models(self.comfy, models_txt, "-Delete", models_dir=ext_models)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertTrue(keep_ext.exists())
        self.assertFalse(del_ext.exists())
        self.assertTrue(comfy_unlisted.exists(), "Unlisted files under ComfyUI/models must not be touched")

    def test_retired_weights_are_not_downloaded_or_deleted(self):
        catalog = (HERE / "models.txt").read_text(encoding="utf-8")
        active = [line for line in catalog.splitlines() if line.startswith("https://")]
        self.assertFalse(any(word in line.lower() for line in active
                             for word in ("pixal3d", "vecshape", "/moge/")))
        keep = self.root / "preserve.txt"
        keep.write_text("[preserve]\n" + "\n".join(
            line for line in catalog.splitlines() if line.startswith("keep ")
        ), encoding="utf-8")
        models = self.comfy / "models"
        saved = [write_file(models / path) for path in (
            "Kandinsky3D/geo/config.json", "VecShape_int8/dit/model.safetensors",
            "facebook/dinov2-large/config.json", "diffusion_models/pixal3d_bf16.safetensors",
            "vae/trellis_2_shape_vae_bf16.safetensors.part",
        )]
        stale = write_file(models / "diffusion_models/pixal3d_bf16.safetensors.old")
        result = run_install_models(self.comfy, keep, "-Delete")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(all(path.exists() for path in saved))
        self.assertFalse(stale.exists())

    def test_keep_protects_managed_dir_unless_skipped_and_links_custom_paths(self):
        comfy_models = self.comfy / "models"
        ext_models = self.root / "shared_models"
        models_txt = self.root / "models.txt"
        models_txt.write_text(
            "\n".join(
                [
                    "[managed]",
                    "keep custom_pack",
                    "link models/custom_pack -> custom_pack",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        kept_a = write_file(ext_models / "custom_pack/ckpt/weights.safetensors", b"w" * 128)
        kept_b = write_file(ext_models / "custom_pack/third_party/src.py", b"print(1)\n")
        stale = write_file(ext_models / "other/old.safetensors", b"s" * 128)

        res = run_install_models(self.comfy, models_txt, "-Delete", models_dir=ext_models)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertTrue(kept_a.exists())
        self.assertTrue(kept_b.exists())
        self.assertFalse(stale.exists())
        link_path = comfy_models / "custom_pack"
        self.assertTrue(link_path.exists())
        self.assertTrue((link_path / "ckpt/weights.safetensors").exists())

        res_skip = run_install_models(self.comfy, models_txt, "-Delete", "-Skip", "managed", models_dir=ext_models)
        self.assertEqual(res_skip.returncode, 0, res_skip.stdout + res_skip.stderr)
        self.assertFalse(kept_a.exists())
        self.assertFalse(kept_b.exists())

    def test_installer_runs_on_sync_not_dry_run_and_skips_when_section_skipped(self):
        ext_models = self.root / "shared_models"
        log_file = self.root / "installer.log"
        ps1_installer = self.root / "custom_dl.ps1"
        ps1_installer.write_text(
            "param([string]$ModelsDir, [string]$ComfyUI, [string]$Tag)\n"
            f"[IO.File]::AppendAllText('{log_file}', \"$ModelsDir|$ComfyUI|$Tag|$env:MODELS_FORCE`n\")\n"
            "$out = Join-Path $ModelsDir 'custom_pack/model.bin'\n"
            "New-Item -ItemType Directory -Path (Split-Path -Parent $out) -Force | Out-Null\n"
            "[IO.File]::WriteAllText($out, 'ok')\n",
            encoding="utf-8",
        )
        models_txt = self.root / "models.txt"
        models_txt.write_text(
            "\n".join(
                [
                    "[managed]",
                    "keep custom_pack",
                    "installer custom_dl.ps1 -Tag v1",
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        dry = run_install_models(self.comfy, models_txt, "-DryRun", models_dir=ext_models)
        self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
        self.assertIn("custom_dl.ps1", dry.stdout)
        self.assertFalse(log_file.exists(), "DryRun must not execute installers")

        skipped = run_install_models(self.comfy, models_txt, "-Skip", "managed", models_dir=ext_models)
        self.assertEqual(skipped.returncode, 0, skipped.stdout + skipped.stderr)
        self.assertFalse(log_file.exists(), "-Skip must not execute skipped section installers")

        synced = run_install_models(self.comfy, models_txt, "-Force", models_dir=ext_models)
        self.assertEqual(synced.returncode, 0, synced.stdout + synced.stderr)
        self.assertTrue((ext_models / "custom_pack/model.bin").exists())
        self.assertIn("|v1|1", log_file.read_text(encoding="utf-8"))

    def test_python_installer_receives_models_and_comfy_and_propagates_failure(self):
        import sys
        ext_models = self.root / "shared_models"
        py_installer = self.root / "custom_py.py"
        py_installer.write_text(
            "import os, sys\n"
            "from pathlib import Path\n"
            "models_dir, comfy_dir, mode = sys.argv[1], sys.argv[2], sys.argv[3]\n"
            "if mode == 'fail':\n"
            "    sys.exit(2)\n"
            "out = Path(models_dir) / 'py_pack/data.txt'\n"
            "out.parent.mkdir(parents=True, exist_ok=True)\n"
            "out.write_text(f'{comfy_dir}|{os.environ[\"MODELS_DIR\"]}', encoding='utf-8')\n",
            encoding="utf-8",
        )
        models_txt = self.root / "models.txt"
        models_txt.write_text("[py]\nkeep py_pack\ninstaller custom_py.py ok\n", encoding="utf-8")

        ok = run_install_models(self.comfy, models_txt, "-Python", sys.executable, models_dir=ext_models)
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertTrue((ext_models / "py_pack/data.txt").exists())

        models_txt.write_text("[py]\nkeep py_pack\ninstaller custom_py.py fail\n", encoding="utf-8")
        fail = run_install_models(self.comfy, models_txt, "-Python", sys.executable, models_dir=ext_models)
        self.assertEqual(fail.returncode, 1, fail.stdout + fail.stderr)
        self.assertIn("FAILED", fail.stdout)


class HairDeckModelsTests(unittest.TestCase):
    def _make_fake_hairdeck(self, root: Path, comfy: Path):
        dl = comfy / "custom_nodes/ComfyUI-HairDeck/HairDeck/scripts/setup/download_weights.py"
        write_file(dl, b"# stub\n")
        return dl

    def test_sync_skips_gated_without_token_and_short_circuits_when_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            comfy = base / "ComfyUI"
            models = base / "models"
            dl = self._make_fake_hairdeck(base, comfy)
            with patch.dict(os.environ, {}, clear=True), \
                 patch.object(hairdeck_models, "has_hf_token", return_value=False), \
                 patch.object(hairdeck_models.subprocess, "run") as run:
                hairdeck_models.sync_hairdeck_models(models, comfy)
            cmd = run.call_args.args[0]
            self.assertEqual(cmd[:3], [hairdeck_models.sys.executable, "-I", str(dl)])
            self.assertEqual(cmd[3:], ["--root", str(models / "hairdeck"), "--only", *hairdeck_models.UNGATED_ITEMS])

            # Populate all ungated + gated files and verify fast-path skips subprocess
            hd = models / "hairdeck"
            write_file(hd / "config.json", json.dumps({"data": {"test_data": {"files": ["data/test.bin"]}}}).encode())
            write_file(hd / "MANIFEST.json", json.dumps({"files": ["ckpt/a.safetensors", "data/test.bin"]}).encode())
            write_file(hd / "ckpt/a.safetensors", b"ok")
            for f in ("model.safetensors", "birefnet.py", "BiRefNet_config.py", "config.json"):
                write_file(hd / "third_party/weights/birefnet_matting" / f, b"ok")
            write_file(hd / "third_party/sam3_src/sam3/__init__.py", b"")
            write_file(hd / "third_party/dinov3_src/hubconf.py", b"")
            write_file(hd / "third_party/weights/sam3/sam3.pt", b"ok")
            write_file(hd / "third_party/weights/dinov3/model.safetensors", b"ok")

            with patch.object(hairdeck_models, "has_hf_token", return_value=True), \
                 patch.object(hairdeck_models.subprocess, "run") as run:
                hairdeck_models.sync_hairdeck_models(models, comfy)
            run.assert_not_called()

    def test_sync_includes_gated_when_token_present_and_requires_node_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            comfy = base / "ComfyUI"
            models = base / "models"
            with self.assertRaises(FileNotFoundError):
                hairdeck_models.sync_hairdeck_models(models, comfy)
            self._make_fake_hairdeck(base, comfy)
            with patch.object(hairdeck_models, "has_hf_token", return_value=True), \
                 patch.object(hairdeck_models.subprocess, "run") as run:
                hairdeck_models.sync_hairdeck_models(models, comfy)
            cmd = run.call_args.args[0]
            self.assertEqual(
                cmd[3:],
                ["--root", str(models / "hairdeck"), "--only", *hairdeck_models.UNGATED_ITEMS, *hairdeck_models.GATED_ITEMS],
            )


if __name__ == "__main__":
    unittest.main()
