import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from run_workflow import (
    apply_set,
    apply_ui_var_overrides,
    compile_ui_to_api,
    resolve_workflow,
)
from trellis_views import VIEWS, prepare


class ViewPadding(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.paths = {name: Path(folder.name) / f"{name} view.png" for name in VIEWS}
        for name, width in zip(VIEWS, (746, 745, 558, 559)):
            img = Image.new("RGBA", (800, 384))
            img.paste((51, 64, 85, 205), (24, 24, 24 + width, 352))
            img.putpixel((799, 383), (0, 0, 0, 204))
            img.save(self.paths[name])

    def test_runner_arguments_keep_view_bindings_and_common_scale(self):
        plan = prepare(self.paths)
        self.assertEqual(plan["canvas_px"], 764)
        name, *args = plan["args"]
        flags = list(zip(args[::2], args[1::2]))
        graph = json.loads(resolve_workflow(name).read_bytes())
        apply_ui_var_overrides(graph, [v for k, v in flags if k == "--var"], "", can_upload=False)
        api = compile_ui_to_api(graph, {})
        for key, value in flags:
            if key == "--set":
                apply_set(api, value)
        for name, node in zip(VIEWS, ("33", "40", "47", "54")):
            prep = api[node]["inputs"]
            switch = api[prep["image"][0]]["inputs"]
            self.assertEqual(api[switch["on_true"][0]]["inputs"]["image"], self.paths[name].name)
            self.assertEqual(prep["padding"] * 2 + plan["views"][name]["crop_px"], 764)
            self.assertFalse(api[prep["remove_background"][0]]["inputs"]["value"])

    def test_refuse_ambiguous_alpha_or_height(self):
        for mode, size, alpha in [
            ("RGB", 32, 255),
            ("RGBA", 32, 255),
            ("RGBA", 32, 0),
            ("RGBA", 1025, 255),
        ]:
            Image.new(mode, (size, size), (0, 0, 0, alpha)).save(self.paths["back"])
            with self.assertRaises(ValueError):
                prepare(self.paths)
        img = Image.open(self.paths["front"])
        img.putpixel((42, 22), (0, 0, 0, 255))
        img.save(self.paths["back"])
        with self.assertRaisesRegex(ValueError, "height"):
            prepare(self.paths)
