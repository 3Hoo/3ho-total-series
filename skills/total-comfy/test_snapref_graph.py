"""Validate the bundled SnapRef workflow without a GPU or model downloads."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

from install_snapref_moss import install
import run_workflow

HERE = Path(__file__).parent
WORKFLOW = HERE / "workflows/ref-to-image-moss-snapref.json"


class SnapRefGraphTests(unittest.TestCase):
    def setUp(self):
        self.graph = json.loads(WORKFLOW.read_text(encoding="utf-8"))

    def test_describe_workflow_discovers_prompt_options_and_all_four_inputs(self):
        report = run_workflow.inspect_ui_variables(self.graph, WORKFLOW)
        self.assertFalse(report["orphan_gets"] or report["unused_sets"])
        public = {"prompt", "seed", "width", "height", "savepath", "ref_count", "strength", "fidelity",
                  "weight_1", "weight_2", "weight_3", "weight_4"}
        self.assertLessEqual(public, set(report["variables"]))
        inputs = {n["title"] for n in report["direct_inputs"]}
        inputs.update(name for name, value in report["variables"].items()
                      if (value["source"] or {}).get("type") == "LoadImage"
                      and (value["source"] or {}).get("slot") == 0)
        self.assertEqual(inputs, {f"ref{i}_image" for i in range(1, 5)})
        self.assertEqual([n["type"] for n in report["output_nodes"]], ["SaveImage"])

    def test_compiled_prompt_uses_empty_latent_and_pairs_references_with_masks(self):
        for count in (1, 2, 3, 4):
            with self.subTest(ref_count=count):
                graph = json.loads(WORKFLOW.read_text(encoding="utf-8"))
                run_workflow.apply_ui_var_overrides(
                    graph, [f"ref_count={count}", "prompt=A cat in a library", "seed=42", "width=832",
                            "height=1216", "weight_2=0.25", "fidelity=0.75", "savepath=gen/test",
                            *(f"ref{i}_image=cat{i}.png" for i in range(1, count + 1))],
                    "", can_upload=False,
                )
                api = run_workflow.compile_ui_to_api(graph, {})
                by_type = lambda name: next(n["inputs"] for n in api.values() if n["class_type"] == name)
                def upstream(value):
                    return api[value[0]]["inputs"]

                sample = by_type("KSampler")
                latent = by_type("EmptyFlux2LatentImage")
                self.assertEqual(upstream(sample["latent_image"]), latent)
                self.assertEqual(upstream(sample["seed"])["value"], 42)
                self.assertEqual(upstream(latent["width"])["value"], 832)
                self.assertEqual(upstream(latent["height"])["value"], 1216)
                self.assertEqual(upstream(upstream(sample["positive"])["text"])["value"], "A cat in a library")
                self.assertEqual(upstream(by_type("SaveImage")["filename_prefix"])["value"], "gen/test")
                snap = by_type("SnapRefMossAdvanced")
                self.assertEqual(upstream(by_type("SkipLayerGuidanceDiTSimple")["model"]), snap)
                self.assertEqual(upstream(snap["fidelity"])["value"], 0.75)
                self.assertEqual(upstream(snap["weight_2"])["value"], 0.25)
                self.assertEqual(snap["mask_1"], [snap["image_1"][0], 1])
                self.assertEqual(upstream(snap["image_1"])["image"], "cat1.png")
                for i in range(2, 5):
                    pic = upstream(snap[f"image_{i}"])
                    mask = upstream(snap[f"mask_{i}"])
                    self.assertEqual(mask["on_true"], [pic["on_true"][0], 1])
                    self.assertEqual(mask["switch"], pic["switch"])
                    compare = upstream(pic["switch"])
                    self.assertEqual(compare["comparison"], "a >= b")
                    self.assertEqual(upstream(compare["a"])["value"], count)
                    self.assertEqual(upstream(compare["b"])["value"], i)
                    if i <= count:
                        self.assertEqual(upstream(pic["on_true"])["image"], f"cat{i}.png")
                schema = {"LoadImage": {"input": {"required": {"image": [[f"cat{i}.png" for i in range(1,count+1)]]}}}}
                self.assertEqual(
                    {api[n]["_meta"]["title"] for n in run_workflow.gated_missing_images(api, schema)},
                    {f"ref{i}_image" for i in range(count + 1, 5)},
                )


class SnapRefInstallerTests(unittest.TestCase):
    def test_only_moss_package_and_its_web_directory_are_loaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            checkout = Path(tmp) / "ComfyUI-SnapRef-Moss" / "_upstream"
            pkg = checkout / "comfyui_nodes" / "snapref_moss"
            (pkg / "web").mkdir(parents=True)
            (checkout / "__init__.py").write_text("raise AssertionError('Anima entry point must not run')\n")
            (pkg / "__init__.py").write_text(
                "NODE_CLASS_MAPPINGS = {'SnapRefMossAdvanced': object}\n"
                "NODE_DISPLAY_NAME_MAPPINGS = {}\nWEB_DIRECTORY = './web'\n")
            install(checkout)
            init = checkout.parent / "__init__.py"
            shim = init.read_bytes()
            install(checkout)
            self.assertEqual(init.read_bytes(), shim)
            spec = importlib.util.spec_from_file_location("_test_snapref_shim", init)
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            try:
                spec.loader.exec_module(module)
                self.assertEqual(set(module.NODE_CLASS_MAPPINGS), {"SnapRefMossAdvanced"})
                self.assertTrue((init.parent / module.WEB_DIRECTORY).is_dir())
            finally:
                for name in tuple(sys.modules):
                    if name == spec.name or name.startswith(spec.name + "."):
                        del sys.modules[name]


if __name__ == "__main__":
    unittest.main()
