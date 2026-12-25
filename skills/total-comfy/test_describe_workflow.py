"""Offline checks for handwritten sidecars and the active workflow catalog."""
import json
import os
import re
import tempfile
from pathlib import Path

from describe_workflow import START, END, update_description
from run_workflow import apply_ui_var_overrides, compile_ui_to_api, inspect_ui_variables, output_files, resolve_workflow

HERE = Path(__file__).resolve().parent
CATALOG = HERE / "workflows"


def test_sidecar_scaffolding_preserves_manual_text():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "example.json"
        sidecar, changed = update_description(path)
        assert changed and "## 입력 설명" in sidecar.read_text(encoding="utf-8")
        before, after = "# Manual\n\n", "\n\n수기 설명 | <image1>.\n"
        sidecar.write_text(before + START + "\nstale inventory\n" + END + after, encoding="utf-8")
        assert update_description(path)[1]
        expected = before + after
        assert sidecar.read_text(encoding="utf-8") == expected
        assert not update_description(path)[1]
        for broken in (START, END, END + START, START + START + END):
            sidecar.write_text(broken, encoding="utf-8")
            try:
                update_description(path)
            except ValueError:
                assert sidecar.read_text(encoding="utf-8") == broken
            else:
                raise AssertionError("Malformed markers accepted")


def test_workflow_lookup_is_cwd_independent_for_bare_names():
    cwd = Path.cwd()
    with tempfile.TemporaryDirectory() as tmp:
        try:
            os.chdir(tmp)
            assert resolve_workflow("image-edit-ph3.json") == CATALOG / "image-edit-ph3.json"
            assert resolve_workflow("ImageEdit.json") == CATALOG / "deprecated/ImageEdit.json"
            assert resolve_workflow("./ImageEdit.json") == Path(tmp) / "ImageEdit.json"
        finally:
            os.chdir(cwd)


def test_active_sidecars_and_catalog_match_graphs():
    paths = sorted(CATALOG.glob("*.json"))
    links = set(re.findall(r"\]\(workflows/([^/]+)\.md\)", (HERE / "samples.md").read_text(encoding="utf-8")))
    assert links == {path.stem for path in paths}
    for path in paths:
        assert path.with_suffix(".md").is_file(), path
        graph = json.loads(path.read_bytes())
        for scope in (graph, *graph.get("definitions", {}).get("subgraphs", [])):
            assert not inspect_ui_variables(scope)["orphan_gets"], path
        assert compile_ui_to_api(graph, {}), path


def test_renamed_mesh_routes_keep_their_input_contracts():
    cases = {
        "3d-rig-skintokens": (["MeshPath=3d/model.glb"], {"3852": {"mesh_path": "3d/model.glb"}}),
        "3d-retopo-squadgen": (["MeshPath=3d/model.glb"], {"13": {"mesh_path": "3d/model.glb"}}),
        "3d-texture-ultratex": (["uv_mode=keep_existing", "SavePath=UltraTex/test"], {
            "71": {"uv_mode": "keep_existing"}, "83": {"filename_prefix": "UltraTex/test"},
        }),
    }
    for name, (args, expected) in cases.items():
        graph = json.loads(resolve_workflow(name + ".json").read_bytes())
        apply_ui_var_overrides(graph, args, "", can_upload=False)
        api = compile_ui_to_api(graph, {})
        for node, inputs in expected.items():
            assert all(api[node]["inputs"][key] == value for key, value in inputs.items())
        # Load3D needs the browser's view of the model: a job sent by API stops at it.
        assert all(node["class_type"] != "Load3D" for node in api.values())


def test_a_result_told_by_its_address_is_downloaded():
    told = {"skintokens_mesh": ["/view?filename=a%20rig.glb&type=output&subfolder=3d/rig"]}
    assert output_files(told) == [{"filename": "a rig.glb", "type": "output", "subfolder": "3d/rig"}]
    assert output_files({"images": [{"filename": "in.png", "type": "input"}]}) == []


if __name__ == "__main__":
    test_sidecar_scaffolding_preserves_manual_text()
    test_workflow_lookup_is_cwd_independent_for_bare_names()
    test_active_sidecars_and_catalog_match_graphs()
    test_renamed_mesh_routes_keep_their_input_contracts()
    print("OK")
