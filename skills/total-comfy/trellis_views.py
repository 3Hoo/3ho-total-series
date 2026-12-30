"""Compute scale-preserving runner arguments for registered visualbruno RGBA views, offline."""

import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image
from run_workflow import apply_ui_var_overrides, compile_ui_to_api, resolve_workflow

WORKFLOW = "3d-gen-trellis2-mv-visualbruno.json"
VIEWS = ("front", "back", "left", "right")


def preprocessors():
    graph = json.loads(resolve_workflow(WORKFLOW).read_bytes())
    bindings = [f"{name}={name}.png" for name in VIEWS]
    apply_ui_var_overrides(graph, bindings, "", can_upload=False)
    api = compile_ui_to_api(graph, {})
    result = {}
    for node_id, node in api.items():
        if node["class_type"] != "Trellis2PreProcessImage":
            continue
        inputs = node["inputs"]
        switch = api[inputs["image"][0]]["inputs"]
        join = api[switch["on_false"][0]]["inputs"]
        image = api[join["image"][0]]["inputs"]["image"]
        result[Path(image).stem] = (node_id, inputs["max_size"])
    if set(result) != set(VIEWS):
        raise ValueError("Unexpected workflow bindings; check the visualbruno sidecar")
    return result


def crop_side(image, max_size):
    if image.mode != "RGBA" or image.format != "PNG" or max(image.size) > max_size:
        raise ValueError(f"Expected RGBA PNG, longest side <= {max_size}px")
    alpha = image.getchannel("A")
    box = alpha.point(lambda a: 255 if a > 204 else 0).getbbox()
    if not box or alpha.getextrema()[0] != 0:
        raise ValueError("Missing transparent background or foreground above alpha 204")
    x, y, right, bottom = box
    # Upstream measures inclusive pixel indices, then takes an integer half-width.
    side = (max(right - x, bottom - y) - 1) // 2 * 2
    if side < 2:
        raise ValueError("Foreground too small")
    return side, box


def prepare(paths):
    nodes = preprocessors()
    views = {}
    for name in VIEWS:
        path = paths[name].resolve(strict=True)
        with Image.open(path) as image:
            side, box = crop_side(image, nodes[name][1])
        views[name] = {
            "crop_px": side,
            "bbox": box,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
    if len({v["bbox"][3] - v["bbox"][1] for v in views.values()}) != 1:
        raise ValueError("Register the same full object height at alpha > 204 before padding")
    canvas = max(v["crop_px"] for v in views.values()) + 20
    args = [WORKFLOW, "--var", "RemoveBackground=false"]
    for name, view in views.items():
        view["padding"] = (canvas - view["crop_px"]) // 2
        args.extend(
            [
                "--var",
                f"{name}={paths[name].resolve()}",
                "--set",
                f"{nodes[name][0]}.inputs.padding={view['padding']}",
            ]
        )
    return {"canvas_px": canvas, "views": views, "args": args}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in VIEWS:
        parser.add_argument("--" + name, type=Path, required=True)
    try:
        print(json.dumps(prepare(vars(parser.parse_args()))))
    except (ValueError, OSError, KeyError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
