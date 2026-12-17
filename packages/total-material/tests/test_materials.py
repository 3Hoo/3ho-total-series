from copy import deepcopy
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from total_preview import MaterialContractError, SlotSpec, build_ue_recipe, normalize_materials


SHOWCASES = Path(__file__).resolve().parents[3] / "research" / "legacy-models"
UV0, UV1 = "TEXCOORD_0", "TEXCOORD_1"


def showcase(module, case):
    directory = SHOWCASES / f"total-{module}" / "showcase" / case
    asset = json.loads((directory / "asset.json").read_text(encoding="utf-8"))
    bindings = json.loads((directory / "bindings.json").read_text(encoding="utf-8"))
    return directory, asset, bindings


def head_slots(asset):
    return [SlotSpec(part, f"{part}_NPR", (UV0, UV1)) for part in asset["parts"]]


class ProducerMaterialsTest(unittest.TestCase):
    def test_prop_atlas_and_deterministic_unreal_bindings(self):
        _, asset, bindings = showcase("prop", "jrpg_chest")
        slots = [SlotSpec(part["name"], "M_TotalProp_PBR", ("UV0",)) for part in asset["parts"]]
        inputs = normalize_materials(asset, bindings, slots)
        recipe = build_ue_recipe(inputs)
        self.assertEqual(len(inputs.slots), 6)
        self.assertIsNone(inputs.glb_sha256)
        self.assertEqual({tex.uv_set for slot in inputs.slots for tex in slot.textures}, {UV0})
        self.assertEqual(inputs.slots[0].textures[-1].channels, (("R", "AO"), ("G", "Roughness"), ("B", "Metallic")))
        self.assertEqual(recipe["schema"], "total.preview.bindings/1")
        self.assertNotIn("glb_sha256", recipe)
        self.assertEqual(len({master["name"] for master in recipe["masters"]}), 6)
        for master, instance in zip(recipe["masters"], recipe["instances"], strict=True):
            self.assertTrue(master["name"].startswith("M_"))
            self.assertTrue(instance["name"].startswith("MI_"))
            self.assertEqual(instance["parent"], master["name"])
            self.assertEqual(master["shading_model"], "MSM_DefaultLit")
            maps = instance["textures"]
            self.assertEqual(set(maps), {"base_color", "normal", "orm"})
            self.assertTrue(maps["base_color"]["srgb"])
            self.assertEqual(maps["orm"]["channels"], {"R": "AO", "G": "Roughness", "B": "Metallic"})
            self.assertEqual(maps["orm"]["compression"], "TC_Masks")
            self.assertFalse(maps["normal"]["srgb"])
            self.assertEqual(maps["normal"]["normal_space"], "OpenGL_+Y")
            self.assertEqual(maps["normal"]["target_normal_space"], "DirectX_-Y")
            self.assertTrue(maps["normal"]["flip_green_channel"])
        reordered = normalize_materials(asset, bindings, reversed(slots))
        self.assertEqual(json.dumps(recipe), json.dumps(build_ue_recipe(reordered)))

    def test_head_parts_and_bake_uv(self):
        _, asset, bindings = showcase("head", "styleb_2eye")
        slots = head_slots(asset)
        inputs = normalize_materials(asset, bindings, slots)
        recipe = build_ue_recipe(inputs)
        self.assertEqual(recipe["glb_sha256"], asset["sha256"]["head.glb"])
        self.assertNotIn("engine_status", recipe)
        self.assertNotIn("verified_engine", recipe)
        by_part = {instance["part"]: (master, instance["textures"])
                   for master, instance in zip(recipe["masters"], recipe["instances"], strict=True)}
        self.assertEqual(set(by_part), set(asset["parts"]))
        for part, (master, maps) in by_part.items():
            self.assertEqual(master["shading_model"], "MSM_Unlit")
            self.assertTrue(master["preserve_custom_normals"])
            self.assertEqual(maps["base_color"]["path"], f"{part}.png")
            self.assertEqual(maps["base_color"]["uv_set"], UV1)
            self.assertEqual(maps["base_color"]["sha256"], asset["sha256"][f"{part}.png"])
            self.assertEqual(set(maps), {"base_color", "face_sdf", "ilm"} if part == "Skin" else {"base_color"})
        self.assertEqual(by_part["Skin"][1]["face_sdf"]["channels"], {"R": "+X", "G": "-X"})
        self.assertEqual(by_part["Eyebrow_Eyelash"][0]["blend_mode"], "BLEND_Masked")
        self.assertTrue(by_part["Hair"][0]["two_sided"])

    def test_head_without_hair_and_authoritative_organ_uv(self):
        _, asset, bindings = showcase("head", "styleb_triclops_elf")
        slots = [SlotSpec(spec.part, spec.slot, (UV0,), UV0) if spec.part == "Eye_L" else spec
                 for spec in head_slots(asset)]
        materials = {slot.part: slot for slot in normalize_materials(asset, bindings, slots).slots}
        self.assertNotIn("Hair", materials)
        self.assertEqual(materials["Eye_L"].textures[0].uv_set, UV0)

    def test_body_uses_material_track(self):
        for case, workflow, expected in (
            ("female_stylized_npr16", "npr_body", {"base_color", "normal", "ao", "ilm"}),
            ("female_realistic_pbr24", "pbr", {"base_color", "normal", "orm"}),
        ):
            with self.subTest(case=case):
                _, asset, bindings = showcase("body", case)
                inputs = normalize_materials(asset, bindings, [SlotSpec("Body", "MAT_TotalBody", (UV0,))])
                self.assertEqual(inputs.glb_sha256, asset["glb_sha256"])
                recipe = build_ue_recipe(inputs)
                instance = recipe["instances"][0]
                self.assertEqual(recipe["masters"][0]["workflow"], workflow)
                self.assertEqual(set(instance["textures"]), expected)
                self.assertEqual(instance["scalars"]["NormalStrength"], 0.35 if workflow == "npr_body" else 1.0)

    def test_required_uv_slots_and_maps_are_validated(self):
        _, asset, bindings = showcase("head", "styleb_2eye")
        slots = head_slots(asset)
        skin = next(slot for slot in slots if slot.part == "Skin")
        wrong_skin = SlotSpec(skin.part, skin.slot, (UV0,))
        with self.assertRaisesRegex(MaterialContractError, "Skin/Skin_NPR.*TEXCOORD_1"):
            normalize_materials(asset, bindings, [wrong_skin if slot == skin else slot for slot in slots])
        with self.assertRaisesRegex(MaterialContractError, "duplicate slot"):
            normalize_materials(asset, bindings, [*slots, skin])
        with self.assertRaisesRegex(MaterialContractError, "missing slots.*Skin"):
            normalize_materials(asset, bindings, [slot for slot in slots if slot != skin])
        del bindings["textures"]["FaceSDF_Map.png"]
        with self.assertRaisesRegex(MaterialContractError, "Skin/Skin_NPR.*FaceSDF_Map"):
            normalize_materials(asset, bindings, slots)

    def test_rejects_conflicting_producer_metadata(self):
        _, asset, bindings = showcase("body", "female_realistic_pbr24")
        slots = [SlotSpec("Body", "MAT_TotalBody", (UV0,))]
        with self.assertRaisesRegex(MaterialContractError, "conflicts with asset"):
            normalize_materials(asset, bindings, slots, glb_sha256="0" * 64)
        invalid = deepcopy(bindings)
        invalid["material_track"] = "npr_anime"
        with self.assertRaisesRegex(MaterialContractError, "material_track"):
            normalize_materials(asset, invalid, slots)
        invalid = deepcopy(bindings)
        invalid["textures"]["ORM.png"] = "sRGB"
        with self.assertRaisesRegex(MaterialContractError, "Body/MAT_TotalBody.*orm.*linear"):
            normalize_materials(asset, invalid, slots)
        asset["textures"]["Normal.png"] = "sRGB"
        with self.assertRaisesRegex(MaterialContractError, "Body/MAT_TotalBody asset Normal.png.*linear"):
            normalize_materials(asset, bindings, slots)

    def test_body_producer_orm_channels(self):
        _, asset, bindings = showcase("body", "female_realistic_pbr24")
        slots = [SlotSpec("Body", "MAT_TotalBody", (UV0,))]
        original = normalize_materials(asset, bindings, slots)
        channels = {"R": "AO", "G": "Roughness", "B": "Metallic"}
        for name, manifest in (("asset", asset), ("bindings", bindings)):
            with self.subTest(manifest=name), patch.dict(manifest, orm_channels=channels):
                self.assertEqual(normalize_materials(asset, bindings, slots), original)
                manifest["orm_channels"] = dict(channels, R="Roughness", G="AO")
                with self.assertRaisesRegex(MaterialContractError, rf"Body/MAT_TotalBody.*{name} orm_channels"):
                    normalize_materials(asset, bindings, slots)


class TextureOverrideTest(unittest.TestCase):
    def setUp(self):
        self.directory, self.asset, self.bindings = showcase("head", "styleb_2eye")
        self.slots = head_slots(self.asset)
        # Use tracked metadata bytes to exercise file identity without image or GLB fixtures.
        self.path = "bindings.json"
        self.sha256 = hashlib.sha256((self.directory / self.path).read_bytes()).hexdigest()
        self.row = {
            "part": "Eye_L", "slot": "Eye_L_NPR", "uv_set": "BakeUV", "semantic": "base_color",
            "path": self.path, "color_space": "sRGB", "sha256": self.sha256,
        }
        self.texture_set = {
            "schema": "total.texture.set/1",
            "glb_sha256": self.asset["sha256"]["head.glb"],
            "maps": [self.row],
        }

    def normalize(self):
        return normalize_materials(self.asset, self.bindings, self.slots, texture_set=self.texture_set,
                                   texture_set_dir=self.directory)

    def test_replaces_only_the_target_and_preserves_manifest(self):
        original = normalize_materials(self.asset, self.bindings, self.slots)
        unchanged_documents = deepcopy((self.asset, self.bindings, self.texture_set))
        replaced = self.normalize()
        self.assertEqual((self.asset, self.bindings, self.texture_set), unchanged_documents)
        for before, after in zip(original.slots, replaced.slots, strict=True):
            if before.part == "Eye_L":
                self.assertEqual(after.textures[0].path, self.path)
                self.assertEqual(after.textures[0].sha256, self.sha256)
                self.assertEqual(after.textures[0].source, "override")
            else:
                self.assertEqual(before, after)
        recipe = build_ue_recipe(replaced)
        instance = next(instance for instance in recipe["instances"] if instance["part"] == "Eye_L")
        self.assertEqual(instance["textures"]["base_color"]["source"], "override")
        self.assertEqual(instance["textures"]["base_color"]["sha256"], self.sha256)

    def test_normal_override_green_flip_matches_source_space(self):
        _, asset, bindings = showcase("body", "female_realistic_pbr24")
        slots = [SlotSpec("Body", "MAT_TotalBody", (UV0,))]
        row = dict(self.row, part="Body", slot="MAT_TotalBody", uv_set="UV0", semantic="normal",
                   color_space="linear")
        texture_set = dict(self.texture_set, glb_sha256=asset["glb_sha256"], maps=[row])
        for space, flip_green in (("OpenGL_+Y", True), ("DirectX_-Y", False)):
            with self.subTest(normal_space=space):
                row["normal_space"] = space
                inputs = normalize_materials(asset, bindings, slots, glb_sha256=asset["glb_sha256"].upper(),
                                             texture_set=texture_set, texture_set_dir=self.directory)
                texture = build_ue_recipe(inputs)["instances"][0]["textures"]["normal"]
                self.assertEqual((texture["source"], texture["path"], texture["sha256"]),
                                 ("override", self.path, self.sha256))
                self.assertEqual(texture["normal_space"], space)
                self.assertEqual(texture["target_normal_space"], "DirectX_-Y")
                self.assertEqual(texture["compression"], "TC_Normalmap")
                self.assertEqual(texture["flip_green_channel"], flip_green)
        del row["normal_space"]
        with self.assertRaisesRegex(MaterialContractError, "normal_space"):
            normalize_materials(asset, bindings, slots, texture_set=texture_set, texture_set_dir=self.directory)

    def test_orm_override_channels_must_match_canonical_mapping(self):
        channels = {"B": "Metallic", "G": "Roughness", "R": "AO"}
        for module, case, slot_name in (
            ("body", "female_realistic_pbr24", "MAT_TotalBody"),
            ("prop", "jrpg_chest", "M_TotalProp_PBR"),
        ):
            producer_dir, asset, bindings = showcase(module, case)
            self.assertNotEqual(producer_dir, self.directory)
            parts = [part["name"] for part in asset["parts"]] if module == "prop" else asset["parts"]
            slots = [SlotSpec(part, slot_name, (UV0,)) for part in parts]
            digest = asset.get("glb_sha256", "a" * 64)
            original = normalize_materials(asset, bindings, slots, glb_sha256=digest)
            row = dict(self.row, part="Body", slot=slot_name, uv_set="UV0", semantic="orm", color_space="linear")
            texture_set = dict(self.texture_set, glb_sha256=digest)
            for fields in ({}, {"channels": channels}):
                with self.subTest(module=module, fields=fields):
                    texture_set["maps"] = [dict(row, **fields)]
                    inputs = normalize_materials(asset, bindings, slots, glb_sha256=digest,
                                                 texture_set=texture_set, texture_set_dir=self.directory)
                    self.assertEqual(inputs.slots[1:], original.slots[1:])
                    maps = build_ue_recipe(inputs)["instances"][0]["textures"]
                    for semantic, filename in (("base_color", "BaseColor.png"), ("normal", "Normal.png")):
                        self.assertEqual((maps[semantic]["source"], maps[semantic]["path"]), ("producer", filename))
                    orm = maps["orm"]
                    self.assertEqual((orm["source"], orm["path"], orm["sha256"]), ("override", self.path, self.sha256))
                    self.assertEqual(orm["channels"], channels)
            for invalid in (None, {"R": "AO", "G": "Roughness"}, dict(channels, R="Roughness", G="AO"),
                            dict(channels, A="Alpha"), dict(channels, R="ao"), "AO"):
                with self.subTest(module=module, channels=invalid):
                    texture_set["maps"] = [dict(row, channels=invalid)]
                    with self.assertRaisesRegex(MaterialContractError, rf"Body/{slot_name} \(orm\).*channels"):
                        normalize_materials(asset, bindings, slots, glb_sha256=digest,
                                            texture_set=texture_set, texture_set_dir=self.directory)

    def test_rejects_identity_contract_and_file_mismatches(self):
        for changes, message in (
            ({"part": "Eye_R"}, "unknown part or slot"),
            ({"slot": "Other"}, "unknown part or slot"),
            ({"uv_set": UV0}, "expected map UV set"),
            ({"semantic": "orm"}, "outside the slot map contract"),
            ({"part": "Skin", "slot": "Skin_NPR", "semantic": "face_sdf"}, "must be preserved"),
            ({"color_space": "linear"}, "color_space"),
            ({"normal_space": None}, "only applies to normal maps"),
            ({"path": "missing.json"}, "cannot read texture"),
            ({"sha256": "0" * 64}, "SHA-256 mismatch"),
            ({"sha256": "bad digest"}, "SHA-256 hex digest"),
        ):
            with self.subTest(changes=changes):
                self.texture_set["maps"] = [dict(self.row, **changes)]
                with self.assertRaisesRegex(MaterialContractError, message):
                    self.normalize()
        self.texture_set["maps"] = [self.row, dict(self.row, uv_set=UV1)]
        with self.assertRaisesRegex(MaterialContractError, "duplicate texture override"):
            self.normalize()
        self.texture_set["glb_sha256"] = "0" * 64
        with self.assertRaisesRegex(MaterialContractError, "must match the source GLB"):
            self.normalize()

    def test_override_requires_known_glb_digest(self):
        _, asset, bindings = showcase("prop", "jrpg_chest")
        slots = [SlotSpec(part["name"], "M_TotalProp_PBR", (UV0,)) for part in asset["parts"]]
        texture_set = dict(self.texture_set, glb_sha256=asset["source_sha256"], maps=[])
        with self.assertRaisesRegex(MaterialContractError, "must match the source GLB"):
            normalize_materials(asset, bindings, slots, texture_set=texture_set, texture_set_dir=self.directory)

    def test_rejects_nonportable_paths_and_symlink_escape(self):
        for path in ("../bindings.json", "nested/../bindings.json", "./bindings.json", "/bindings.json",
                     "X:bindings.json", "nested\\bindings.json", "//share/bindings.json", "NUL.json",
                     "bindings.json:stream", "", "file:///bindings.json"):
            with self.subTest(path=path):
                self.row["path"] = path
                with self.assertRaisesRegex(MaterialContractError, "relative texture path"):
                    self.normalize()
        self.row["path"] = self.path
        outside = self.directory.parent / "styleb_triclops_elf" / "bindings.json"
        resolve = Path.resolve

        def resolve_link(path, *, strict=False):
            return resolve(outside if path == self.directory / self.path else path, strict=strict)

        with patch.object(Path, "resolve", resolve_link):
            with self.assertRaisesRegex(MaterialContractError, "inside the manifest directory"):
                self.normalize()
