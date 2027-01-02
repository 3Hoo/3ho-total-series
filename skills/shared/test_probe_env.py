"""Skill discovery must follow managed links without installing or replacing anything."""
import contextlib
import io
import json
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import probe_env


class BlenderBridgeTests(unittest.TestCase):
    def probe(self):
        provider = next(p for p in probe_env.KNOWN if p["id"] == "blender_mcp")
        return probe_env.probe(provider, ".")

    def test_missing_binary_does_not_probe_a_port(self):
        with patch("shutil.which", return_value=None), patch("socket.create_connection") as connect:
            self.assertEqual(self.probe()["status"], "unavailable")
            connect.assert_not_called()

    def test_read_only_ping_without_launch(self):
        with patch("shutil.which", return_value="rust-blender-mcp"), patch("subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, b"pong\r\n")
            self.assertEqual(self.probe()["status"], "ok")
            self.assertEqual(run.call_args.args[0], ["rust-blender-mcp", "--read-only", "call", '"Ping"'])

    def test_no_session_bad_reply_or_timeout(self):
        with patch("shutil.which", return_value="rust-blender-mcp"), patch("subprocess.run") as run:
            for reply in (subprocess.CompletedProcess([], 1, b"pong"), subprocess.CompletedProcess([], 0, b""),
                          subprocess.TimeoutExpired("ping", 3), OSError("launch failed")):
                with self.subTest(reply=reply):
                    run.side_effect = [reply]
                    result = self.probe()
                    self.assertEqual(result["status"], "unavailable")
                    self.assertFalse(result["usable_tasks"])


class SkillDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.preferred = self.root / "unreal-skills" / "unreal-mcp" / "SKILL.md"
        self.legacy = self.root / "legacy" / "SKILL.md"
        self.blender = self.root / "blender-skills" / "blender-core" / "SKILL.md"
        self.enterContext(patch.object(probe_env, "UNREAL_SKILL_SEARCH_PATHS", (self.preferred, self.legacy)))
        self.enterContext(patch.object(probe_env, "BLENDER_SKILL_PATH", self.blender))

    def make_skill(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test skill", encoding="utf-8")

    def test_preferred_path_wins_over_legacy(self):
        self.make_skill(self.preferred)
        self.make_skill(self.legacy)
        self.assertEqual(probe_env.find_installed_unreal_mcp_skill(), self.preferred)

    def test_legacy_fallback_and_directory_rejected(self):
        self.preferred.mkdir(parents=True)
        self.make_skill(self.legacy)
        self.assertEqual(probe_env.find_installed_unreal_mcp_skill(), self.legacy)

    def test_directory_symlink_and_broken_link(self):
        target = self.root / "upstream"
        self.make_skill(target / "unreal-mcp" / "SKILL.md")
        link = self.root / "unreal-skills"
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"Directory symlinks unavailable: {exc}")
        report = probe_env.installed_skills()["unreal-mcp"]
        self.assertEqual(report["path"], str(self.preferred))
        self.assertEqual(report["resolved_path"], str(target / "unreal-mcp" / "SKILL.md"))
        (target / "unreal-mcp" / "SKILL.md").unlink()
        (target / "unreal-mcp").rmdir()
        target.rmdir()
        self.assertIsNone(probe_env.find_installed_unreal_mcp_skill())
        self.make_skill(self.legacy)
        self.assertEqual(probe_env.find_installed_unreal_mcp_skill(), self.legacy)

    def test_blender_report_and_missing_skills(self):
        self.assertEqual(probe_env.installed_skills(), {"unreal-mcp": None, "blender-core": None})
        self.make_skill(self.blender)
        self.assertEqual(probe_env.installed_skills()["blender-core"]["path"], str(self.blender))

    def test_ensure_missing_fails_before_registry_or_network(self):
        with patch.object(probe_env, "load_registry") as registry, patch.object(probe_env, "probe") as network:
            with contextlib.redirect_stderr(io.StringIO()) as error:
                self.assertEqual(probe_env.main(["--ensure-unreal-skill"]), 1)
            self.assertIn("No skills were installed or overwritten", error.getvalue())
            registry.assert_not_called()
            network.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_existing_skill_ensure_writes_capabilities_without_replacing_skill(self):
        self.make_skill(self.preferred)
        report_path = self.root / "capabilities.json"
        registry_path = self.root / "providers.json"
        # A current-schema registry keeps this test offline; schema migration is covered separately
        registry_path.write_text(json.dumps({"schema": probe_env.REGISTRY_SCHEMA, "providers": []}), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            result = probe_env.main([
                "--ensure-unreal-skill", "--registry", str(registry_path),
                "--json-out", str(report_path),
            ])
        self.assertEqual(result, 0)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(report["skills"]["unreal-mcp"]["path"], str(self.preferred))
        self.assertEqual(self.preferred.read_text(encoding="utf-8"), "test skill")


class ExecutableAndComfyContractTests(unittest.TestCase):
    """An installation folder is not an executable, and ComfyUI follows the total-comfy skill contract."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.enterContext(patch.dict(probe_env.os.environ, {}, clear=False))
        probe_env.os.environ.pop("3HO_COMFY_WORKFLOW", None)

    def test_directory_is_not_an_executable(self):
        probe_env.os.environ["BLENDER_EXE"] = str(self.root)
        with patch.object(probe_env.shutil, "which", return_value=None):
            self.assertIsNone(probe_env._cli_found("{BLENDER_EXE}|blender"))
            report = {e["name"]: e for e in probe_env.check_stage0_env_vars()}
        self.assertEqual(report["BLENDER_EXE"]["status"], "invalid_path")
        exe = self.root / "blender.exe"
        exe.write_bytes(b"")
        probe_env.os.environ["BLENDER_EXE"] = str(exe)
        self.assertEqual(probe_env._cli_found("{BLENDER_EXE}|blender"), f"$BLENDER_EXE -> {exe}")

    def test_comfy_local_needs_no_workflow_env(self):
        names = {spec["name"] for spec in probe_env.ENV_VARS_SPEC}
        self.assertNotIn("3HO_COMFY_WORKFLOW", names)
        comfy = next(p for p in probe_env.KNOWN if p["id"] == "comfy_local")
        with patch.object(probe_env, "_http_ok", return_value=True), \
                patch.object(probe_env, "probe_comfy_workflows", return_value=({}, [])) as workflows:
            result = probe_env.probe(comfy, probe_env.workflow_dir())
        self.assertEqual(result["status"], "ok", result["problems"])
        workflows.assert_called_once()
        # Every advertised task needs a bundled workflow.
        mapped = {t for tasks in probe_env.COMFY_WORKFLOW_TASKS.values() for t in tasks}
        self.assertLessEqual(set(result["usable_tasks"]), mapped)

    def test_default_workflow_dir_is_the_bundled_catalog(self):
        bundled = probe_env.SKILLS_DIR / "total-comfy" / "workflows"
        self.assertEqual(Path(probe_env.workflow_dir()), bundled)
        mapped = probe_env.COMFY_WORKFLOW_TASKS
        self.assertEqual(mapped["text-to-image-moss.json"], ["image_gen"])
        self.assertEqual(mapped["video-gen-minimaxh3.json"], ["video_gen"])
        self.assertIn("3d-gen-trellis2-mv.json", mapped)
        for name in ("vecshape", "pixal3d", "pixal3d-mv"):
            self.assertNotIn(f"3d-gen-{name}.json", mapped)
        for name in ("kandinsky3d", "trellis2-visualbruno", "trellis2-mv-visualbruno"):
            self.assertEqual(mapped[f"3d-gen-{name}.json"], ["image_to_3d"])
        for suffix in ("", "-mv", "-visualbruno", "-visualbruno-mv"):
            self.assertEqual(mapped[f"3d-refine-direct3d-v3{suffix}.json"], ["mesh_refine"])
        self.assertNotIn("3d-refine-hi3d.json", mapped)
        self.assertNotIn("Highpoly.json", mapped)
        self.assertNotIn("ImageGeneration.json", mapped)
        if bundled.is_dir():
            missing = [n for n in probe_env.COMFY_WORKFLOW_TASKS if not (bundled / n).is_file()]
            self.assertEqual(missing, [])

    def test_stale_registry_is_migrated_with_policy_kept(self):
        registry_path = self.root / "providers.json"
        stale = {"id": "comfy_local", "policy": "never",
                 "probe": {"env": ["3HO_COMFY_WORKFLOW"], "http": "{COMFY_URL}/system_stats"}}
        registry_path.write_text(json.dumps({"schema": 6, "providers": [
            stale, {"id": "blender_mcp", "policy": "ask", "probe": {"tcp": "127.0.0.1:9876"}},
        ]}), encoding="utf-8")
        fake = {"status": "unavailable", "problems": [], "detail": [], "usable_tasks": [],
                "task_state": {}, "warnings": []}
        with patch.object(probe_env, "probe", side_effect=lambda p, *a: {**fake, "id": p["id"]}), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(probe_env.main(["--registry", str(registry_path)]), 0)
        saved = json.loads(registry_path.read_text(encoding="utf-8"))
        comfy = next(p for p in saved["providers"] if p["id"] == "comfy_local")
        self.assertNotIn("3HO_COMFY_WORKFLOW", json.dumps(saved))
        self.assertEqual(comfy["policy"], "never")
        self.assertIn("mesh_refine", comfy["tasks"])
        bridge = next(p for p in saved["providers"] if p["id"] == "blender_mcp")
        self.assertEqual(bridge["policy"], "ask")
        self.assertEqual(bridge["probe"], {"rust_blender_mcp": True})
        self.assertEqual(saved["schema"], probe_env.REGISTRY_SCHEMA)


if __name__ == "__main__":
    unittest.main()
