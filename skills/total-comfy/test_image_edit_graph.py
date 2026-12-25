"""Regression checks for the P-H3 working resolution and save gate."""
import json
import math

from run_workflow import apply_ui_var_overrides, compile_ui_to_api, resolve_workflow


def test_ph3_working_resolution():
    graph = json.loads(resolve_workflow("image-edit-ph3.json").read_bytes())
    apply_ui_var_overrides(graph, ["width=512", "height=768", "seed=42", "autosave=false"], "", can_upload=False)
    api = compile_ui_to_api(graph, {})

    def inputs(node):
        return api[str(node)]["inputs"]

    def source(link):
        return api[link[0]]["inputs"]

    refine, conditioning, final = inputs(4197), inputs(4198), inputs(4235)
    assert refine["resolution_steps"] == 32 and refine["megapixels"] == ["4237", 0]
    assert conditioning["images.image_1"] == ["4197", 0]
    width, height = (conditioning[axis] for axis in ("width", "height"))
    assert width != final["width"] and height != final["height"]
    for slot, axis, value in ((0, "width", 512), (1, "height", 768)):
        size = source(final[axis])
        assert source(size["on_false"])["value"] == value
        assert size["on_true"] == ["4033", slot]
    for link in (width, height):
        assert source(link)["values.a"] == final["width"]
        assert source(link)["values.b"] == final["height"]
    assert source(inputs(4202)["noise_seed"])["value"] == 42
    gate = source(inputs(4082)["images"])
    assert gate["in"] == inputs(4081)["images"] == ["4235", 0]
    assert source(gate["continue"])["value"] is False

    def evaluate(link, w, h):
        return eval(source(link)["expression"], {"__builtins__": {}},
                    {"a": w, "b": h, "max": max, "sqrt": math.sqrt, "ceil": math.ceil})

    for w, h in ((128, 128), (512, 768), (1920, 1080), (2048, 2048), (4096, 2160), (777, 333), (32, 2048)):
        work_w, work_h = (evaluate(link, w, h) for link in (width, height))
        assert work_w % 32 == work_h % 32 == 0
        assert work_w * work_h >= 2048 * 2048
        scale = max(1, math.sqrt(4194304 / (w * h)))
        assert 0 <= work_w - w * scale < 32
        assert 0 <= work_h - h * scale < 32
        assert evaluate(refine["megapixels"], w, h) >= 4


def test_qwen_refiner_reads_the_source_alone():
    """Unused references are empty: the prompt refiner must not batch them with the source."""
    graph = json.loads(resolve_workflow("image-edit-qwen.json").read_bytes())
    apply_ui_var_overrides(graph, ["do_refine_prompt=true", "ref_count=0"], "", can_upload=False)
    api = compile_ui_to_api(graph, {})
    refiner = next(node for node in api.values() if node["class_type"] == "TextGenerate")
    assert api[refiner["inputs"]["image"][0]]["class_type"] == "LoadImage"
