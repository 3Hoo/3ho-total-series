"""Data contracts, UE5 54-bone hierarchy, variable even-N ring validation, and manifest schemas for TotalBody."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
import os
from pathlib import Path
import struct
from typing import Any, Literal

import numpy as np

from total_core.paths import resolve_blender_bin, resolve_ue_root
from total_core.sockets import (
    MIN_RING_SOCKET_VERTICES,
    NECK_SOCKET_VERTEX_COUNT,
    _require_strict_int,
    resolve_neck_socket_from_manifest,
    validate_license_gate,
)

SCHEMA_BODY_ASSET = "total.body.asset/1"
SCHEMA_BODY_BINDINGS = "total.body.bindings/1"
SCHEMA_BODY_REPORT = "total.body.report/1"
SCHEMA_CHARACTER_ASSET = "total.character.asset/1"
SCHEMA_CHARACTER_BINDINGS = "total.character.bindings/1"

MATERIAL_TRACKS: tuple[str, ...] = ("npr_anime", "pbr_realistic")
SKINNING_BACKENDS: tuple[str, ...] = ("anatomical_loop", "skintokens_hybrid")

CANONICAL_HEAD_CONTROLS_18: tuple[str, ...] = (
    "Blink_L",
    "Blink_R",
    "JawOpen",
    "Smile_L",
    "Smile_R",
    "BrowUp",
    "LookLeft",
    "LookRight",
    "LookUp",
    "LookDown",
    "Viseme_A",
    "Viseme_I",
    "Viseme_U",
    "Viseme_E",
    "Viseme_O",
    "Angry",
    "Sad",
    "Surprised",
)
EXPECTED_HEAD_PART_MORPH_TARGETS: dict[str, tuple[str, ...]] = {
    "Eye_L": ("LookLeft", "LookRight", "LookUp", "LookDown"),
    "Eye_R": ("LookLeft", "LookRight", "LookUp", "LookDown"),
    "Eyebrow_Eyelash": ("Blink_L", "Blink_R", "BrowUp", "Angry", "Sad", "Surprised"),
    "Oral": (
        "JawOpen",
        "Smile_L",
        "Smile_R",
        "Viseme_A",
        "Viseme_I",
        "Viseme_U",
        "Viseme_E",
        "Viseme_O",
        "Angry",
        "Sad",
        "Surprised",
    ),
    "Skin": (
        "Blink_L",
        "Blink_R",
        "JawOpen",
        "Smile_L",
        "Smile_R",
        "BrowUp",
        "Viseme_A",
        "Viseme_I",
        "Viseme_U",
        "Viseme_E",
        "Viseme_O",
        "Angry",
        "Sad",
        "Surprised",
    ),
}
REQUIRED_BODY_GATES: frozenset[str] = frozenset(
    {
        "zero_master_reuse",
        "all_quad",
        "manifold",
        "single_neck_boundary",
        "surface_p95",
        "digit_unwebbed",
        "uv_valid",
        "bake_review_sheet",
        "gltf_occlusion",
        "blend_roundtrip",
        "glb_roundtrip",
    }
)
REQUIRED_HEAD_M7_GATES: frozenset[str] = frozenset(
    {
        "zero_template_reuse",
        "all_quads",
        "surface_p95",
        "ear_helix_fidelity",
        "uv_valid",
        "sdf_valid",
        "albedo_delighted",
        "blend_roundtrip",
        "glb_roundtrip",
    }
)
REQUIRED_BODY_TEXTURES_BY_TRACK: dict[str, tuple[str, ...]] = {
    "pbr_realistic": ("BaseColor.png", "Normal.png", "AO.png", "Roughness.png", "Metallic.png", "ORM.png"),
    "npr_anime": ("BaseColor.png", "Normal.png", "AO.png", "ILM_Mask_Map.png"),
}
REQUIRED_HEAD_TEXTURES_CORE: tuple[str, ...] = (
    "Skin.png",
    "FaceSDF_Map.png",
    "ILM_Mask_Map.png",
    "Eye_L.png",
    "Eye_R.png",
    "Eyebrow_Eyelash.png",
    "Oral.png",
)

FINGER_NAMES: tuple[str, ...] = ("thumb", "index", "middle", "ring", "pinky")
TOE_NAMES: tuple[str, ...] = ("hallux", "toe_2", "toe_3", "toe_4", "toe_5")

UE5_HUMANOID_PARENTS: dict[str, str | None] = {
    "root": None,
    "pelvis": "root",
    "spine_01": "pelvis",
    "spine_02": "spine_01",
    "spine_03": "spine_02",
    "neck_01": "spine_03",
    "neck_02": "neck_01",
    "head": "neck_02",
    "clavicle_l": "spine_03",
    "upperarm_l": "clavicle_l",
    "lowerarm_l": "upperarm_l",
    "hand_l": "lowerarm_l",
    "thumb_01_l": "hand_l",
    "thumb_02_l": "thumb_01_l",
    "thumb_03_l": "thumb_02_l",
    "index_01_l": "hand_l",
    "index_02_l": "index_01_l",
    "index_03_l": "index_02_l",
    "middle_01_l": "hand_l",
    "middle_02_l": "middle_01_l",
    "middle_03_l": "middle_02_l",
    "ring_01_l": "hand_l",
    "ring_02_l": "ring_01_l",
    "ring_03_l": "ring_02_l",
    "pinky_01_l": "hand_l",
    "pinky_02_l": "pinky_01_l",
    "pinky_03_l": "pinky_02_l",
    "clavicle_r": "spine_03",
    "upperarm_r": "clavicle_r",
    "lowerarm_r": "upperarm_r",
    "hand_r": "lowerarm_r",
    "thumb_01_r": "hand_r",
    "thumb_02_r": "thumb_01_r",
    "thumb_03_r": "thumb_02_r",
    "index_01_r": "hand_r",
    "index_02_r": "index_01_r",
    "index_03_r": "index_02_r",
    "middle_01_r": "hand_r",
    "middle_02_r": "middle_01_r",
    "middle_03_r": "middle_02_r",
    "ring_01_r": "hand_r",
    "ring_02_r": "ring_01_r",
    "ring_03_r": "ring_02_r",
    "pinky_01_r": "hand_r",
    "pinky_02_r": "pinky_01_r",
    "pinky_03_r": "pinky_02_r",
    "thigh_l": "pelvis",
    "calf_l": "thigh_l",
    "foot_l": "calf_l",
    "ball_l": "foot_l",
    "thigh_r": "pelvis",
    "calf_r": "thigh_r",
    "foot_r": "calf_r",
    "ball_r": "foot_r",
}

UE5_HUMANOID_BONES_54: tuple[str, ...] = tuple(UE5_HUMANOID_PARENTS.keys())
assert len(UE5_HUMANOID_BONES_54) == 54


def _validate_even_count(name: str, value: int, *, minimum: int = MIN_RING_SOCKET_VERTICES) -> int:
    n = _require_strict_int(value, name)
    if n < int(minimum) or (n % 2) != 0:
        raise ValueError(f"{name} must be an even integer >= {minimum}, got {value!r}")
    return n


@dataclass(frozen=True)
class RingCountsSpec:
    neck: int = NECK_SOCKET_VERTEX_COUNT
    shoulder: int = 20
    elbow: int = 16
    wrist: int = 16
    finger: int = 8
    hip: int = 20
    knee: int = 16
    ankle: int = 16
    toe: int = 8

    def __post_init__(self) -> None:
        for fname in ("neck", "shoulder", "elbow", "wrist", "finger", "hip", "knee", "ankle", "toe"):
            _validate_even_count(fname, getattr(self, fname), minimum=MIN_RING_SOCKET_VERTICES)

    def to_dict(self) -> dict[str, int]:
        return {
            "neck": int(self.neck),
            "shoulder": int(self.shoulder),
            "elbow": int(self.elbow),
            "wrist": int(self.wrist),
            "finger": int(self.finger),
            "hip": int(self.hip),
            "knee": int(self.knee),
            "ankle": int(self.ankle),
            "toe": int(self.toe),
        }


@dataclass(frozen=True)
class BodyBuildConfig:
    source_path: Path
    source_license: str
    out_dir: Path
    case_id: str = "total_body_out"
    object_name: str | None = None
    material_track: Literal["npr_anime", "pbr_realistic"] = "npr_anime"
    skinning_backend: Literal["anatomical_loop", "skintokens_hybrid"] = "anatomical_loop"
    ring_counts: RingCountsSpec = field(default_factory=RingCountsSpec)
    mate_head_dir: Path | None = None
    mate_head_license: str | None = None
    strict_production_license: bool = False
    mirror_x: bool = True
    allow_meshlib: bool = False
    verify_ue59: bool = False
    ue_root: Path = field(default_factory=resolve_ue_root)
    blender_bin: Path = field(default_factory=resolve_blender_bin)
    tex_res: int = 2048

    def __post_init__(self) -> None:
        scope = "production_core" if self.strict_production_license else "asset_source"
        validate_license_gate(self.source_license, scope=scope)
        if self.material_track not in MATERIAL_TRACKS:
            raise ValueError(f"Unsupported material_track {self.material_track!r}; expected {MATERIAL_TRACKS}")
        if self.skinning_backend not in SKINNING_BACKENDS:
            raise ValueError(
                f"Unsupported skinning_backend {self.skinning_backend!r}; expected {SKINNING_BACKENDS}"
            )


@dataclass(frozen=True)
class CharacterAssemblyConfig:
    body_dir: Path
    head_dir: Path
    out_dir: Path
    case_id: str = "assembled_character"
    head_license: str | None = None
    strict_production_license: bool = False
    verify_ue59: bool = False
    ue_root: Path = field(default_factory=resolve_ue_root)
    blender_bin: Path = field(default_factory=resolve_blender_bin)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_and_validate_glb_container(glb_path: Path) -> tuple[dict[str, Any], bytes, int]:
    """Strictly validates GLB 2.0 binary container header, chunk framing, asset version, and single embedded buffer."""
    raw = Path(glb_path).read_bytes()
    if len(raw) < 28:
        raise ValueError(f"Truncated GLB file ({len(raw)} bytes) in {glb_path}")
    magic, version, declared_len = struct.unpack_from("<III", raw, 0)
    if magic != 0x46546C67:
        raise ValueError(f"Invalid GLB magic {magic:#x} in {glb_path}")
    if version != 2:
        raise ValueError(f"Unsupported GLB version {version} in {glb_path} (expected 2)")
    if declared_len != len(raw):
        raise ValueError(f"GLB declared length {declared_len} != actual file size {len(raw)} in {glb_path}")
    json_len, json_type = struct.unpack_from("<II", raw, 12)
    if json_type != 0x4E4F534A:
        raise ValueError(f"Invalid GLB JSON chunk type {json_type:#x} in {glb_path}")
    if json_len == 0 or (json_len % 4) != 0 or 20 + json_len + 8 > len(raw):
        raise ValueError(f"Invalid GLB JSON chunk length {json_len} in {glb_path}")
    json_bytes = raw[20 : 20 + json_len]
    if b"\x00" in json_bytes:
        raise ValueError(f"GLB JSON chunk contains forbidden NUL byte in {glb_path}")
    doc = json.loads(json_bytes.decode("utf-8"))
    if not isinstance(doc, dict):
        raise ValueError(f"GLB JSON root must be an object in {glb_path}")
    asset_hdr = doc.get("asset")
    if not isinstance(asset_hdr, dict) or asset_hdr.get("version") != "2.0":
        raise ValueError(f"GLB JSON asset.version must be '2.0' in {glb_path}, got {asset_hdr!r}")
    if "minVersion" in asset_hdr and asset_hdr["minVersion"] != "2.0":
        raise ValueError(f"Unsupported GLB asset.minVersion={asset_hdr['minVersion']!r} in {glb_path}")
    bin_off = 20 + json_len
    bin_len, bin_type = struct.unpack_from("<II", raw, bin_off)
    if bin_type != 0x004E4942:
        raise ValueError(f"Invalid GLB BIN chunk type {bin_type:#x} in {glb_path}")
    if bin_len == 0 or (bin_len % 4) != 0 or bin_off + 8 + bin_len != len(raw):
        raise ValueError(
            f"Invalid GLB BIN chunk framing (off={bin_off}, len={bin_len}, file={len(raw)}) in {glb_path}"
        )
    buffers = doc.get("buffers")
    if not isinstance(buffers, list) or len(buffers) != 1 or not isinstance(buffers[0], dict):
        raise ValueError(f"GLB must declare exactly one embedded buffer in {glb_path}")
    if "uri" in buffers[0]:
        raise ValueError(f"GLB buffer[0] must be embedded without external 'uri' in {glb_path}")
    buf0_len = buffers[0].get("byteLength")
    if isinstance(buf0_len, bool) or not isinstance(buf0_len, int) or buf0_len <= 0 or buf0_len > bin_len:
        raise ValueError(f"Invalid GLB buffer[0].byteLength={buf0_len!r} (bin_len={bin_len}) in {glb_path}")
    bin_chunk_data = raw[bin_off + 8 : bin_off + 8 + bin_len]
    pad_len = bin_len - buf0_len
    if pad_len > 3 or any(b != 0 for b in bin_chunk_data[buf0_len:]):
        raise ValueError(
            f"GLB BIN chunk carries invalid trailing padding (bin_len={bin_len}, buf0_len={buf0_len}) in {glb_path}"
        )
    return doc, bin_chunk_data[:buf0_len], buf0_len


def parse_and_validate_blend_meshes(blend_path: Path) -> dict[str, dict[str, Any]]:
    """Parses Blender 5.x .blend DNA1 Mesh blocks and float32 vertex positions without spawning Blender."""
    import zstandard as zstd

    bpath = Path(blend_path)
    raw = bpath.read_bytes()
    if raw.startswith(b"\x28\xb5\x2f\xfd"):
        with bpath.open("rb") as fh:
            raw = zstd.ZstdDecompressor().stream_reader(fh).read()
    if len(raw) < 64 or raw[:12] != b"BLENDER17-01":
        raise ValueError(f"Unsupported or corrupt Blender 5.x .blend header in {bpath}")

    pos = 17
    blocks: list[tuple[bytes, int, int, int, int, bytes]] = []
    dna_bytes: bytes | None = None
    while pos + 32 <= len(raw):
        code, sdna, old, blen, nr = struct.unpack_from("<4siQqq", raw, pos)
        if blen < 0 or pos + 32 + blen > len(raw):
            raise ValueError(f"Truncated .blend BHead block in {bpath}")
        data = raw[pos + 32 : pos + 32 + blen]
        pos += 32 + blen
        if code == b"ENDB":
            break
        if code == b"DNA1":
            dna_bytes = data
        blocks.append((code, sdna, old, blen, nr, data))
    if dna_bytes is None or not dna_bytes.startswith(b"SDNANAME"):
        raise ValueError(f"Missing or corrupt DNA1 block in {bpath}")

    p = 8
    n_names = struct.unpack_from("<i", dna_bytes, p)[0]
    p += 4
    names: list[str] = []
    for _ in range(n_names):
        end = dna_bytes.index(b"\x00", p)
        names.append(dna_bytes[p:end].decode("ascii"))
        p = end + 1
    p = (p + 3) & ~3
    if dna_bytes[p : p + 4] != b"TYPE":
        raise ValueError(f"Corrupt DNA1 TYPE section in {bpath}")
    p += 4
    n_types = struct.unpack_from("<i", dna_bytes, p)[0]
    p += 4
    types: list[str] = []
    for _ in range(n_types):
        end = dna_bytes.index(b"\x00", p)
        types.append(dna_bytes[p:end].decode("ascii"))
        p = end + 1
    p = (p + 3) & ~3
    if dna_bytes[p : p + 4] != b"TLEN":
        raise ValueError(f"Corrupt DNA1 TLEN section in {bpath}")
    p += 4
    tlens = struct.unpack_from(f"<{n_types}H", dna_bytes, p)
    p += 2 * n_types
    p = (p + 3) & ~3
    if dna_bytes[p : p + 4] != b"STRC":
        raise ValueError(f"Corrupt DNA1 STRC section in {bpath}")
    p += 4
    n_structs = struct.unpack_from("<i", dna_bytes, p)[0]
    p += 4
    structs: dict[str, dict[str, int]] = {}
    for _ in range(n_structs):
        t_idx, n_fields = struct.unpack_from("<HH", dna_bytes, p)
        p += 4
        fields: dict[str, int] = {}
        off = 0
        for _ in range(n_fields):
            ft, fn = struct.unpack_from("<HH", dna_bytes, p)
            p += 4
            nm = names[fn]
            is_ptr = "*" in nm or nm.startswith("(*")
            arr_mul = 1
            if "[" in nm:
                for part in nm.split("[")[1:]:
                    arr_mul *= int(part.split("]")[0])
            sz = (8 if is_ptr else tlens[ft]) * arr_mul
            fields[nm] = off
            off += sz
        structs[types[t_idx]] = fields

    req_dna_structs = ("Mesh", "ID", "Attribute", "AttributeStorage", "AttributeArray")
    if any(s not in structs for s in req_dna_structs):
        raise ValueError(f"Missing required Mesh/Attribute DNA structs in {bpath}")
    mf = structs["Mesh"]
    idf = structs["ID"]
    af = structs["Attribute"]
    asf = structs["AttributeStorage"]
    aaf = structs["AttributeArray"]
    attr_tlen = int(tlens[types.index("Attribute")])
    attr_arr_tlen = int(tlens[types.index("AttributeArray")])
    name_off = next(v for k, v in idf.items() if k.startswith("name["))
    tv_off = mf["totvert"]
    po_ptr_off = mf["*poly_offset_indices"]
    as_off = mf["attribute_storage"]

    meshes_out: dict[str, dict[str, Any]] = {}
    for i, (code, _sdna, _old, _blen, _nr, data) in enumerate(blocks):
        if code != b"ME\x00\x00":
            continue
        raw_nm = data[name_off : name_off + 66].split(b"\x00", 1)[0].decode("utf-8", errors="ignore")
        if not raw_nm.startswith("ME"):
            continue
        base_nm = raw_nm[2:].strip().split(".")[0]
        if not base_nm or base_nm in meshes_out:
            raise ValueError(f"Empty or duplicate Mesh block {raw_nm!r} in {bpath}")
        tv, te, tp, tl = struct.unpack_from("<iiii", data, tv_off)
        if tv < 3 or tp < 1 or tl < 3:
            raise ValueError(f"Degenerate Mesh {base_nm!r} counts in {bpath}: verts={tv}, polys={tp}, loops={tl}")

        local_by_old: dict[int, bytes] = {}
        j = i + 1
        while j < len(blocks) and blocks[j][0] == b"DATA":
            if blocks[j][2]:
                local_by_old[blocks[j][2]] = blocks[j][5]
            j += 1

        po_ptr = struct.unpack_from("<Q", data, po_ptr_off)[0]
        if po_ptr not in local_by_old or len(local_by_old[po_ptr]) != (tp + 1) * 4:
            raise ValueError(f"Missing or malformed poly_offset_indices for Mesh {base_nm!r} in {bpath}")
        poly_offsets = np.frombuffer(local_by_old[po_ptr], dtype="<i4", count=tp + 1).astype(np.int64).copy()
        if int(poly_offsets[0]) != 0 or int(poly_offsets[-1]) != tl:
            raise ValueError(f"Invalid poly_offset_indices endpoints for Mesh {base_nm!r} in {bpath}")
        poly_sizes = np.diff(poly_offsets)
        expected_poly_n = 3 if base_nm == "Hair" else 4
        if not bool(np.all(poly_sizes == expected_poly_n)):
            raise ValueError(
                f"Mesh {base_nm!r} in {bpath} contains polygon(s) with cardinality != {expected_poly_n} "
                f"(sizes={sorted({int(x) for x in poly_sizes.tolist()})[:8]})"
            )

        dna_ptr = struct.unpack_from("<Q", data, as_off + asf["*dna_attributes"])[0]
        dna_num = struct.unpack_from("<i", data, as_off + asf["dna_attributes_num"])[0]
        if dna_num <= 0 or dna_ptr not in local_by_old or len(local_by_old[dna_ptr]) < dna_num * attr_tlen:
            raise ValueError(f"Missing or malformed AttributeStorage for Mesh {base_nm!r} in {bpath}")
        attr_raw = local_by_old[dna_ptr]
        attr_map: dict[str, tuple[int, bytes]] = {}
        for k_a in range(dna_num):
            base_a = k_a * attr_tlen
            nm_ptr = struct.unpack_from("<Q", attr_raw, base_a + af["*name"])[0]
            if nm_ptr not in local_by_old:
                continue
            anm = local_by_old[nm_ptr].split(b"\x00", 1)[0].decode("utf-8", errors="ignore")
            st_type = struct.unpack_from("<b", attr_raw, base_a + af["storage_type"])[0]
            arr_ptr = struct.unpack_from("<Q", attr_raw, base_a + af["*data"])[0]
            if st_type == 0 and arr_ptr in local_by_old and len(local_by_old[arr_ptr]) >= attr_arr_tlen:
                aa_buf = local_by_old[arr_ptr]
                raw_ptr = struct.unpack_from("<Q", aa_buf, aaf["*data"])[0]
                a_sz = int(struct.unpack_from("<q", aa_buf, aaf["size"])[0])
                is_single = int(struct.unpack_from("<b", aa_buf, aaf["is_single"])[0])
                if is_single == 0 and raw_ptr in local_by_old:
                    attr_map[anm] = (a_sz, local_by_old[raw_ptr])

        if "position" not in attr_map or attr_map["position"][0] != tv or len(attr_map["position"][1]) != tv * 12:
            raise ValueError(f"Missing or malformed position attribute for Mesh {base_nm!r} in {bpath}")
        pos_arr = np.frombuffer(attr_map["position"][1], dtype="<f4", count=tv * 3).reshape(tv, 3).astype(np.float64).copy()
        if not np.all(np.isfinite(pos_arr)):
            raise ValueError(f"Non-finite position values for Mesh {base_nm!r} in {bpath}")

        if ".corner_vert" not in attr_map or attr_map[".corner_vert"][0] != tl or len(attr_map[".corner_vert"][1]) != tl * 4:
            raise ValueError(f"Missing or malformed .corner_vert attribute for Mesh {base_nm!r} in {bpath}")
        cv_arr = np.frombuffer(attr_map[".corner_vert"][1], dtype="<i4", count=tl).astype(np.int64).copy()
        if int(cv_arr.min()) < 0 or int(cv_arr.max()) >= tv or len(np.unique(cv_arr)) != tv:
            raise ValueError(f"Invalid or orphan .corner_vert indices for Mesh {base_nm!r} in {bpath}")

        meshes_out[base_nm] = {
            "totvert": int(tv),
            "totedge": int(te),
            "totpoly": int(tp),
            "totloop": int(tl),
            "pos": pos_arr,
            "poly_offsets": poly_offsets,
            "corner_vert": cv_arr,
        }
    if not meshes_out:
        raise ValueError(f"No Mesh blocks found in {bpath}")
    return meshes_out


def _canon_oriented_tri(a: int, b: int, c: int) -> tuple[int, int, int]:
    """Canonicalizes cyclic triangle vertex order while preserving winding orientation."""
    if a <= b and a <= c:
        return (a, b, c)
    if b <= a and b <= c:
        return (b, c, a)
    return (c, a, b)


def _verify_blend_glb_parity(blend_path: Path, ev: dict[str, Any], *, vid_attr: str) -> None:
    """Enforces 1:1 mesh set, per-polygon cardinality, oriented corner connectivity, VID bijection, and Euclidean 3D parity."""
    blend_meshes = parse_and_validate_blend_meshes(blend_path)
    glb_bases = set(ev["mesh_bases"])
    if set(blend_meshes.keys()) != glb_bases:
        raise ValueError(
            f".blend mesh inventory {sorted(blend_meshes.keys())} disagrees with .glb {sorted(glb_bases)} ({blend_path})"
        )
    for m_base in sorted(glb_bases):
        bm = blend_meshes[m_base]
        mi = ev["mesh_info"][m_base]
        if (
            mi.get("vid_attr") != vid_attr
            or mi.get("pb_by_vid") is None
            or mi.get("vid_oriented_tri_set") is None
            or mi.get("all_vids") is None
        ):
            raise ValueError(f"GLB mesh {m_base!r} missing required topological vertex ID attribute {vid_attr!r}")
        if m_base == "Hair":
            if bm["totloop"] != 3 * bm["totpoly"] or bm["totpoly"] != mi["tris"]:
                raise ValueError(
                    f"Hair .blend/.glb triangle count mismatch in {blend_path}: "
                    f"blend=({bm['totpoly']} polys, {bm['totloop']} loops) vs glb={mi['tris']} tris"
                )
        else:
            if bm["totloop"] != 4 * bm["totpoly"] or 2 * bm["totpoly"] != mi["tris"]:
                raise ValueError(
                    f"All-quad part {m_base!r} .blend/.glb count mismatch in {blend_path}: "
                    f"blend=({bm['totpoly']} quads, {bm['totloop']} loops) vs glb={mi['tris']} tris"
                )
        if int(mi["vid_unique_count"]) != int(bm["totvert"]):
            raise ValueError(
                f"Part {m_base!r} unique {vid_attr} count {mi['vid_unique_count']} != .blend totvert {bm['totvert']}"
            )
        glb_oriented_set: set[tuple[int, int, int]] = mi["vid_oriented_tri_set"]
        cv = bm["corner_vert"]
        tl = int(bm["totloop"])
        if m_base == "Hair":
            blend_tri_set = {
                _canon_oriented_tri(int(cv[s]), int(cv[s + 1]), int(cv[s + 2]))
                for s in range(0, tl, 3)
            }
            if len(blend_tri_set) != int(bm["totpoly"]) or blend_tri_set != glb_oriented_set:
                raise ValueError(f"Hair .blend/.glb oriented corner connectivity mismatch in {blend_path}")
        else:
            matched_tris: set[tuple[int, int, int]] = set()
            for s in range(0, tl, 4):
                v0, v1, v2, v3 = int(cv[s]), int(cv[s + 1]), int(cv[s + 2]), int(cv[s + 3])
                if len({v0, v1, v2, v3}) != 4:
                    raise ValueError(f"Part {m_base!r} has degenerate quad in {blend_path}")
                d02_a = _canon_oriented_tri(v0, v1, v2)
                d02_b = _canon_oriented_tri(v0, v2, v3)
                d13_a = _canon_oriented_tri(v0, v1, v3)
                d13_b = _canon_oriented_tri(v1, v2, v3)
                if d02_a in glb_oriented_set and d02_b in glb_oriented_set:
                    matched_tris.add(d02_a)
                    matched_tris.add(d02_b)
                elif d13_a in glb_oriented_set and d13_b in glb_oriented_set:
                    matched_tris.add(d13_a)
                    matched_tris.add(d13_b)
                else:
                    raise ValueError(
                        f"Part {m_base!r} .blend quad winding or connectivity disagrees with .glb in {blend_path}"
                    )
            if matched_tris != glb_oriented_set:
                raise ValueError(f"Part {m_base!r} .blend/.glb oriented face set mismatch in {blend_path}")
        all_vids_m = mi["all_vids"]
        max_euclid_m = max(
            float(np.linalg.norm(mi["pb_by_vid"] - bm["pos"], axis=1).max()),
            float(np.linalg.norm(mi["all_pb"] - bm["pos"][all_vids_m], axis=1).max()),
        )
        if max_euclid_m > 1.0e-4:
            raise ValueError(
                f"Part {m_base!r} .blend vs .glb Euclidean vertex discrepancy {max_euclid_m * 1000.0:.4f}mm exceeds 0.1mm"
            )


def evaluate_validated_glb_scene(glb_path: Path) -> dict[str, Any]:
    """Unified Khronos glTF 2.0 validator & effective §3.7.2.2/§3.7.3.2 skinned/morphed/indexed evaluator."""
    doc, bin_blob, buf0_len = parse_and_validate_glb_container(glb_path)

    allowed_extensions = frozenset({"KHR_materials_unlit", "KHR_materials_specular"})
    ext_used = doc.get("extensionsUsed", [])
    ext_req = doc.get("extensionsRequired", [])
    if (
        not isinstance(ext_used, list)
        or not isinstance(ext_req, list)
        or not all(isinstance(e, str) for e in ext_used)
        or not all(isinstance(e, str) for e in ext_req)
    ):
        raise ValueError(f"GLB {glb_path} has malformed extensionsUsed/extensionsRequired")
    if ext_req:
        raise ValueError(f"GLB {glb_path} declares unsupported required extensions: {ext_req!r}")
    if not set(ext_used).issubset(allowed_extensions):
        raise ValueError(f"GLB {glb_path} uses unsupported extensions: {sorted(set(ext_used) - allowed_extensions)}")

    scenes = doc.get("scenes")
    nodes = doc.get("nodes")
    meshes = doc.get("meshes")
    accessors = doc.get("accessors")
    buffer_views = doc.get("bufferViews")
    materials = doc.get("materials")
    textures = doc.get("textures")
    images = doc.get("images")
    skins = doc.get("skins")
    samplers = doc.get("samplers", [])

    if not all(
        isinstance(x, list) and len(x) > 0
        for x in (scenes, nodes, meshes, accessors, buffer_views, materials, textures, images, skins)
    ):
        raise ValueError(f"GLB {glb_path} is missing required non-empty glTF top-level arrays")
    if not isinstance(samplers, list) or not all(isinstance(s, dict) for s in samplers):
        raise ValueError(f"GLB {glb_path} has malformed samplers array")

    def _is_strict_int(val: Any) -> bool:
        return isinstance(val, int) and not isinstance(val, bool)

    def _is_finite_num(val: Any) -> bool:
        return isinstance(val, (int, float)) and not isinstance(val, bool) and bool(np.isfinite(float(val)))

    # Enforce unique default scene 0 with non-empty root nodes and complete reachability.
    default_scene = doc.get("scene")
    if not _is_strict_int(default_scene) or default_scene != 0 or len(scenes) != 1 or not isinstance(scenes[0], dict):
        raise ValueError(f"GLB {glb_path} must declare exactly one default scene (scene=0, len(scenes)=1)")
    root_nodes = scenes[0].get("nodes")
    if (
        not isinstance(root_nodes, list)
        or not root_nodes
        or not all(_is_strict_int(r) and 0 <= r < len(nodes) for r in root_nodes)
        or len(set(root_nodes)) != len(root_nodes)
    ):
        raise ValueError(f"GLB {glb_path} default scene has empty or invalid root nodes")

    # Enforce unique non-empty names across all nodes and acyclic single-parent hierarchy.
    node_names: list[str] = []
    parents: dict[int, int] = {}
    for ni, nd in enumerate(nodes):
        if not isinstance(nd, dict):
            raise ValueError(f"GLB {glb_path} node[{ni}] must be an object")
        raw_name = nd.get("name")
        if not isinstance(raw_name, str) or not raw_name.strip():
            raise ValueError(f"GLB {glb_path} node[{ni}] is missing a non-empty name")
        node_names.append(raw_name.strip())
        if "children" in nd:
            ch_list = nd["children"]
            if not isinstance(ch_list, list) or not ch_list:
                raise ValueError(f"GLB {glb_path} node[{ni}] has invalid children list")
            for ch in ch_list:
                if not _is_strict_int(ch) or not (0 <= ch < len(nodes)) or ch in parents:
                    raise ValueError(f"GLB {glb_path} node[{ni}] has invalid or multiply-parented child {ch!r}")
                parents[ch] = ni
    if len(set(node_names)) != len(node_names):
        raise ValueError(f"GLB {glb_path} contains duplicate node names")
    for r_idx in root_nodes:
        if r_idx in parents:
            raise ValueError(f"GLB {glb_path} scene root node[{r_idx}] cannot also be a child node")
    for ni in range(len(nodes)):
        seen_chain: set[int] = set()
        cur: int | None = ni
        while cur is not None:
            if cur in seen_chain:
                raise ValueError(f"GLB {glb_path} node hierarchy contains a cycle at node[{ni}]")
            seen_chain.add(cur)
            cur = parents.get(cur)

    reachable_nodes: set[int] = set()
    stack = list(root_nodes)
    while stack:
        cur_n = stack.pop()
        if cur_n in reachable_nodes:
            continue
        reachable_nodes.add(cur_n)
        for ch in nodes[cur_n].get("children", ()):
            if ch not in reachable_nodes:
                stack.append(ch)
    if len(reachable_nodes) != len(nodes):
        raise ValueError(
            f"GLB {glb_path} contains unreachable node(s) outside default scene "
            f"({len(reachable_nodes)}/{len(nodes)} reachable)"
        )

    mat_cache: dict[int, np.ndarray] = {}

    def _node_local_mat(nd: dict[str, Any]) -> np.ndarray:
        has_trs = any(k in nd for k in ("translation", "rotation", "scale"))
        if "matrix" in nd:
            if has_trs:
                raise ValueError(f"GLB {glb_path} node {nd.get('name')!r} defines both matrix and TRS")
            raw_m = nd["matrix"]
            if not isinstance(raw_m, list) or len(raw_m) != 16 or not all(_is_finite_num(v) for v in raw_m):
                raise ValueError(f"GLB {glb_path} node {nd.get('name')!r} has invalid matrix")
            m = np.asarray(raw_m, dtype=np.float64).reshape(4, 4).T
            rot_part = m[:3, :3]
            if (
                not np.allclose(m[3], [0.0, 0.0, 0.0, 1.0], atol=1.0e-5)
                or float(np.max(np.abs(rot_part.T @ rot_part - np.eye(3, dtype=np.float64)))) > 1.0e-3
                or float(np.linalg.det(rot_part)) <= 0.999
            ):
                raise ValueError(f"GLB {glb_path} node {nd.get('name')!r} has non-rigid, sheared, or non-unit-scale matrix")
            return m
        t_raw = nd.get("translation", [0.0, 0.0, 0.0])
        r_raw = nd.get("rotation", [0.0, 0.0, 0.0, 1.0])
        s_raw = nd.get("scale", [1.0, 1.0, 1.0])
        if (
            not isinstance(t_raw, list) or len(t_raw) != 3 or not all(_is_finite_num(v) for v in t_raw)
            or not isinstance(r_raw, list) or len(r_raw) != 4 or not all(_is_finite_num(v) for v in r_raw)
            or not isinstance(s_raw, list) or len(s_raw) != 3 or not all(_is_finite_num(v) for v in s_raw)
        ):
            raise ValueError(f"GLB {glb_path} node {nd.get('name')!r} has malformed TRS")
        qx, qy, qz, qw = [float(x) for x in r_raw]
        q_norm = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
        if abs(q_norm - 1.0) > 1.0e-3:
            raise ValueError(f"GLB {glb_path} node {nd.get('name')!r} has non-unit quaternion (norm={q_norm})")
        s = np.asarray(s_raw, dtype=np.float64)
        if float(np.max(np.abs(s - 1.0))) > 1.0e-4:
            raise ValueError(f"GLB {glb_path} node {nd.get('name')!r} has non-unit scale {s_raw!r}")
        t = np.asarray(t_raw, dtype=np.float64)
        rot = np.array(
            [
                [1.0 - 2.0 * (qy * qy + qz * qz), 2.0 * (qx * qy - qz * qw), 2.0 * (qx * qz + qy * qw)],
                [2.0 * (qx * qy + qz * qw), 1.0 - 2.0 * (qx * qx + qz * qz), 2.0 * (qy * qz - qx * qw)],
                [2.0 * (qx * qz - qy * qw), 2.0 * (qy * qz + qx * qw), 1.0 - 2.0 * (qx * qx + qy * qy)],
            ],
            dtype=np.float64,
        )
        m = np.eye(4, dtype=np.float64)
        m[:3, :3] = rot @ np.diag(s)
        m[:3, 3] = t
        return m

    def _node_world_mat(i: int) -> np.ndarray:
        if i in mat_cache:
            return mat_cache[i]
        lm = _node_local_mat(nodes[i])
        if i in parents:
            lm = _node_world_mat(parents[i]) @ lm
        if not np.all(np.isfinite(lm)):
            raise ValueError(f"GLB {glb_path} node[{i}] produced non-finite world matrix")
        mat_cache[i] = lm
        return lm

    for ni_all in range(len(nodes)):
        wm_all = _node_world_mat(ni_all)
        r_all = wm_all[:3, :3]
        if (
            float(np.max(np.abs(r_all.T @ r_all - np.eye(3, dtype=np.float64)))) > 1.0e-3
            or float(np.linalg.det(r_all)) <= 0.999
        ):
            raise ValueError(f"GLB {glb_path} node {node_names[ni_all]!r} has non-rigid or non-unit-scale world transform")

    def _validate_bv(
        bv_i: Any,
        *,
        forbid_target: bool = False,
        allowed_targets: tuple[int, ...] | None = None,
        forbid_stride: bool = False,
    ) -> tuple[dict[str, Any], int, int]:
        if not _is_strict_int(bv_i) or not (0 <= bv_i < len(buffer_views)) or not isinstance(buffer_views[bv_i], dict):
            raise ValueError(f"GLB {glb_path} invalid bufferView index {bv_i!r}")
        bv = buffer_views[bv_i]
        buf_idx = bv.get("buffer")
        bv_off = bv.get("byteOffset", 0)
        bv_len = bv.get("byteLength")
        if (
            not _is_strict_int(buf_idx)
            or buf_idx != 0
            or not _is_strict_int(bv_off)
            or not _is_strict_int(bv_len)
            or bv_off < 0
            or bv_len <= 0
            or bv_off + bv_len > buf0_len
        ):
            raise ValueError(f"GLB {glb_path} bufferView[{bv_i}] out of buffer[0] bounds")
        if "byteStride" in bv:
            if forbid_stride:
                raise ValueError(f"GLB {glb_path} bufferView[{bv_i}] has forbidden byteStride")
            st = bv["byteStride"]
            if not _is_strict_int(st) or st < 4 or st > 252 or (st % 4) != 0:
                raise ValueError(f"GLB {glb_path} bufferView[{bv_i}] has invalid byteStride={st!r}")
        if "target" in bv:
            if forbid_target:
                raise ValueError(f"GLB {glb_path} bufferView[{bv_i}] has forbidden target={bv['target']!r}")
            tgt = bv["target"]
            valid_targets = allowed_targets if allowed_targets is not None else (34962, 34963)
            if not _is_strict_int(tgt) or tgt not in valid_targets:
                raise ValueError(
                    f"GLB {glb_path} bufferView[{bv_i}] has incompatible target={tgt!r} (expected {valid_targets})"
                )
        return bv, bv_off, bv_len

    comp_map: dict[int, tuple[Any, int]] = {
        5120: (np.int8, 1),
        5121: (np.uint8, 1),
        5122: (np.int16, 2),
        5123: (np.uint16, 2),
        5125: (np.uint32, 4),
        5126: ("<f4", 4),
    }
    type_counts: dict[str, int] = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}

    def _read_validated_accessor(
        acc_i: Any,
        *,
        allowed_ctypes: tuple[int, ...] | None = None,
        expected_type: str | None = None,
        expected_count: int | None = None,
        allow_sparse: bool = False,
        allow_normalized: bool = False,
        require_normalized_for_ints: bool = False,
        scale_normalized: bool = True,
        forbid_stride: bool = False,
        forbid_target: bool = False,
        allowed_targets: tuple[int, ...] | None = None,
    ) -> tuple[dict[str, Any], np.ndarray]:
        if not _is_strict_int(acc_i) or not (0 <= acc_i < len(accessors)) or not isinstance(accessors[acc_i], dict):
            raise ValueError(f"GLB {glb_path} invalid accessor index {acc_i!r}")
        acc = accessors[acc_i]
        sparse = acc.get("sparse")
        if sparse is not None and not allow_sparse:
            raise ValueError(f"GLB {glb_path} accessor[{acc_i}] uses forbidden sparse encoding")
        ct = acc.get("componentType")
        tp = acc.get("type")
        cnt = acc.get("count")
        acc_off = acc.get("byteOffset", 0)
        if (
            ct not in comp_map
            or tp not in type_counts
            or not _is_strict_int(cnt)
            or cnt <= 0
            or not _is_strict_int(acc_off)
            or acc_off < 0
        ):
            raise ValueError(f"GLB {glb_path} accessor[{acc_i}] has invalid format metadata")
        if allowed_ctypes is not None and ct not in allowed_ctypes:
            raise ValueError(f"GLB {glb_path} accessor[{acc_i}] componentType={ct} not in {allowed_ctypes}")
        if expected_type is not None and tp != expected_type:
            raise ValueError(f"GLB {glb_path} accessor[{acc_i}] type={tp!r} != {expected_type!r}")
        if expected_count is not None and cnt != expected_count:
            raise ValueError(f"GLB {glb_path} accessor[{acc_i}] count={cnt} != {expected_count}")
        norm_flag = acc.get("normalized", False)
        if not isinstance(norm_flag, bool):
            raise ValueError(f"GLB {glb_path} accessor[{acc_i}] has non-boolean normalized flag")
        if norm_flag:
            if not allow_normalized or ct not in (5120, 5121, 5122, 5123):
                raise ValueError(f"GLB {glb_path} accessor[{acc_i}] has forbidden normalized=true for componentType={ct}")
        elif require_normalized_for_ints and ct in (5120, 5121, 5122, 5123):
            raise ValueError(f"GLB {glb_path} accessor[{acc_i}] integer componentType={ct} requires normalized=true")

        dt_spec, comp_b = comp_map[ct]
        n_comp = type_counts[tp]
        elem_b = comp_b * n_comp
        dt = np.dtype(dt_spec)
        if (acc_off % comp_b) != 0:
            raise ValueError(f"GLB {glb_path} accessor[{acc_i}] byteOffset={acc_off} misaligned for {comp_b}-byte component")

        if "bufferView" in acc and acc["bufferView"] is not None:
            bv, bv_off, bv_len = _validate_bv(
                acc.get("bufferView"),
                forbid_target=forbid_target,
                allowed_targets=allowed_targets,
                forbid_stride=forbid_stride,
            )
            stride = bv.get("byteStride", elem_b)
            if not _is_strict_int(stride) or stride < elem_b or (stride % comp_b) != 0:
                raise ValueError(f"GLB {glb_path} accessor[{acc_i}] invalid stride={stride}")
            if ((bv_off + acc_off) % comp_b) != 0:
                raise ValueError(f"GLB {glb_path} accessor[{acc_i}] absolute offset misaligned for {comp_b}-byte component")
            if acc_off + (cnt - 1) * stride + elem_b > bv_len:
                raise ValueError(f"GLB {glb_path} accessor[{acc_i}] exceeds bufferView byteLength={bv_len}")
            off = bv_off + acc_off
            raw_slice = np.frombuffer(bin_blob, dtype=np.uint8, count=(cnt - 1) * stride + elem_b, offset=off)
            if n_comp == 1:
                arr = np.ndarray((cnt,), dtype=dt, buffer=raw_slice, strides=(stride,)).copy()
            else:
                arr = np.ndarray((cnt, n_comp), dtype=dt, buffer=raw_slice, strides=(stride, comp_b)).copy()
        elif sparse is not None:
            if acc_off != 0:
                raise ValueError(f"GLB {glb_path} sparse-only accessor[{acc_i}] cannot specify nonzero byteOffset")
            arr = np.zeros((cnt,) if n_comp == 1 else (cnt, n_comp), dtype=dt)
        else:
            raise ValueError(f"GLB {glb_path} accessor[{acc_i}] missing bufferView")

        if sparse is not None:
            if not isinstance(sparse, dict):
                raise ValueError(f"GLB {glb_path} accessor[{acc_i}] sparse must be an object")
            sp_cnt = sparse.get("count")
            sp_idx_d = sparse.get("indices")
            sp_val_d = sparse.get("values")
            if (
                not _is_strict_int(sp_cnt)
                or sp_cnt <= 0
                or sp_cnt > cnt
                or not isinstance(sp_idx_d, dict)
                or not isinstance(sp_val_d, dict)
            ):
                raise ValueError(f"GLB {glb_path} accessor[{acc_i}] malformed sparse payload")
            idx_ct = sp_idx_d.get("componentType")
            if idx_ct not in (5121, 5123, 5125):
                raise ValueError(f"GLB {glb_path} accessor[{acc_i}] invalid sparse index componentType={idx_ct!r}")
            idx_off = sp_idx_d.get("byteOffset", 0)
            val_off = sp_val_d.get("byteOffset", 0)
            if not _is_strict_int(idx_off) or idx_off < 0 or not _is_strict_int(val_off) or val_off < 0:
                raise ValueError(f"GLB {glb_path} accessor[{acc_i}] invalid sparse byteOffset")
            _, idx_bv_off, idx_bv_len = _validate_bv(
                sp_idx_d.get("bufferView"), forbid_target=True, forbid_stride=True
            )
            _, val_bv_off, val_bv_len = _validate_bv(
                sp_val_d.get("bufferView"), forbid_target=True, forbid_stride=True
            )
            idx_dt_spec, idx_b = comp_map[idx_ct]
            if (idx_off % idx_b) != 0 or ((idx_bv_off + idx_off) % idx_b) != 0:
                raise ValueError(f"GLB {glb_path} accessor[{acc_i}] misaligned sparse index offset")
            if (val_off % comp_b) != 0 or ((val_bv_off + val_off) % comp_b) != 0:
                raise ValueError(f"GLB {glb_path} accessor[{acc_i}] misaligned sparse value offset")
            if idx_off + sp_cnt * idx_b > idx_bv_len or val_off + sp_cnt * elem_b > val_bv_len:
                raise ValueError(f"GLB {glb_path} accessor[{acc_i}] sparse data exceeds bufferView bounds")
            sp_indices = np.frombuffer(
                bin_blob, dtype=np.dtype(idx_dt_spec), count=sp_cnt, offset=idx_bv_off + idx_off
            ).astype(np.int64)
            if (
                int(sp_indices.min()) < 0
                or int(sp_indices.max()) >= cnt
                or (sp_cnt > 1 and not bool(np.all(np.diff(sp_indices) > 0)))
            ):
                raise ValueError(f"GLB {glb_path} accessor[{acc_i}] sparse indices out of range or non-increasing")
            sp_vals = np.frombuffer(bin_blob, dtype=dt, count=sp_cnt * n_comp, offset=val_bv_off + val_off)
            if n_comp > 1:
                sp_vals = sp_vals.reshape(sp_cnt, n_comp)
            arr[sp_indices] = sp_vals

        if ct == 5126 and not np.all(np.isfinite(arr)):
            raise ValueError(f"GLB {glb_path} accessor[{acc_i}] contains NaN/Inf")
        if norm_flag and scale_normalized:
            if ct == 5121:
                arr = arr.astype(np.float64) / 255.0
            elif ct == 5123:
                arr = arr.astype(np.float64) / 65535.0
            elif ct == 5120:
                arr = np.maximum(arr.astype(np.float64) / 127.0, -1.0)
            elif ct == 5122:
                arr = np.maximum(arr.astype(np.float64) / 32767.0, -1.0)
        return acc, arr

    if len(skins) != 1 or not isinstance(skins[0], dict):
        raise ValueError(f"GLB {glb_path} must declare exactly one skin")
    sk0 = skins[0]
    raw_joints = sk0.get("joints")
    if (
        not isinstance(raw_joints, list)
        or not raw_joints
        or not all(_is_strict_int(j) and j in reachable_nodes and "mesh" not in nodes[j] for j in raw_joints)
        or len(set(raw_joints)) != len(raw_joints)
    ):
        raise ValueError(f"GLB {glb_path} skin.joints is empty, duplicated, unreachable, or references a mesh node")
    raw_joint_set = set(raw_joints)
    if "skeleton" in sk0:
        sk_root = sk0["skeleton"]
        if not _is_strict_int(sk_root) or sk_root not in reachable_nodes or "mesh" in nodes[sk_root]:
            raise ValueError(f"GLB {glb_path} skin.skeleton={sk_root!r} is invalid, unreachable, or references a mesh node")
        for j_ni in raw_joints:
            cur_anc: int | None = j_ni
            while cur_anc is not None and cur_anc != sk_root:
                cur_anc = parents.get(cur_anc)
            if cur_anc != sk_root:
                raise ValueError(
                    f"GLB {glb_path} skin.skeleton={node_names[sk_root]!r} is not a common ancestor of joint {node_names[j_ni]!r}"
                )
    joint_names = [node_names[j] for j in raw_joints]
    if len(set(joint_names)) != len(joint_names):
        raise ValueError(f"GLB {glb_path} skin.joints contains duplicate joint names")
    _, ibm_flat = _read_validated_accessor(
        sk0.get("inverseBindMatrices"),
        allowed_ctypes=(5126,),
        expected_type="MAT4",
        expected_count=len(raw_joints),
        forbid_stride=True,
        forbid_target=True,
    )
    ibms = ibm_flat.astype(np.float64).reshape(len(raw_joints), 4, 4).transpose(0, 2, 1)
    jm_list: list[np.ndarray] = []
    joint_pb: dict[str, np.ndarray] = {}
    joint_parent: dict[str, str | None] = {}
    joint_ancestors: dict[str, set[str]] = {}
    for k_j, j_node_i in enumerate(raw_joints):
        jw = _node_world_mat(j_node_i)
        jm_list.append(jw @ ibms[k_j])
        jn = joint_names[k_j]
        joint_pb[jn] = np.array([float(jw[0, 3]), -float(jw[2, 3]), float(jw[1, 3])], dtype=np.float64)
        p_idx = parents.get(j_node_i)
        joint_parent[jn] = node_names[p_idx] if p_idx is not None else None
        ancs: set[str] = set()
        cur_p = p_idx
        while cur_p is not None:
            ancs.add(node_names[cur_p])
            cur_p = parents.get(cur_p)
        joint_ancestors[jn] = ancs
    skin_jmats = np.asarray(jm_list, dtype=np.float64)
    if float(np.max(np.abs(skin_jmats - np.eye(4, dtype=np.float64)[None, :, :]))) > 1.0e-3:
        raise ValueError(f"GLB {glb_path} violates rest-bind skinning parity (max |joint_world @ IBM - I| > 1e-3)")

    image_shas: list[str] = []
    for im_i, im in enumerate(images):
        if not isinstance(im, dict):
            raise ValueError(f"GLB {glb_path} image[{im_i}] must be an object")
        if "uri" in im:
            raise ValueError(f"GLB {glb_path} image[{im_i}] carries forbidden external 'uri'")
        _, bv_off, bv_len = _validate_bv(im.get("bufferView"), forbid_target=True, forbid_stride=True)
        img_bytes = bin_blob[bv_off : bv_off + bv_len]
        is_png = img_bytes.startswith(b"\x89PNG\r\n\x1a\n")
        is_jpg = img_bytes.startswith(b"\xff\xd8\xff")
        if not (is_png or is_jpg):
            raise ValueError(f"GLB {glb_path} image[{im_i}] is not a valid embedded PNG/JPEG image")
        mime = im.get("mimeType")
        if mime not in ("image/png", "image/jpeg"):
            raise ValueError(f"GLB {glb_path} image[{im_i}] missing required mimeType ('image/png' or 'image/jpeg')")
        if (is_png and mime != "image/png") or (is_jpg and mime != "image/jpeg"):
            raise ValueError(f"GLB {glb_path} image[{im_i}] mimeType={mime!r} disagrees with image bytes")
        image_shas.append(hashlib.sha256(img_bytes).hexdigest())

    # Enforce strict 1:1 mesh <-> default-scene reachable skinned node bijection with identity local & world matrices.
    mesh_count = len(meshes)
    all_mesh_names: list[str] = []
    for mi, m in enumerate(meshes):
        if not isinstance(m, dict):
            raise ValueError(f"GLB {glb_path} mesh[{mi}] must be an object")
        m_base = str(m.get("name", "")).strip().split(".")[0]
        if not m_base:
            raise ValueError(f"GLB {glb_path} mesh[{mi}] has empty name")
        all_mesh_names.append(m_base)
    if len(set(all_mesh_names)) != mesh_count:
        raise ValueError(f"GLB {glb_path} contains duplicate mesh base names: {all_mesh_names}")

    mesh_to_node_idx: dict[int, int] = {}
    referenced_mesh_names: list[str] = []
    for ni, nd in enumerate(nodes):
        if "mesh" not in nd:
            continue
        m_idx = nd["mesh"]
        if not _is_strict_int(m_idx) or not (0 <= m_idx < mesh_count) or m_idx in mesh_to_node_idx:
            raise ValueError(f"GLB {glb_path} node[{ni}] has invalid or duplicated mesh index {m_idx!r}")
        if not _is_strict_int(nd.get("skin")) or nd.get("skin") != 0:
            raise ValueError(f"GLB {glb_path} mesh node {node_names[ni]!r} must bind skin=0")
        lm = _node_local_mat(nd)
        wm = _node_world_mat(ni)
        if (
            float(np.max(np.abs(lm - np.eye(4, dtype=np.float64)))) > 1.0e-6
            or float(np.max(np.abs(wm - np.eye(4, dtype=np.float64)))) > 1.0e-6
        ):
            raise ValueError(f"GLB {glb_path} skinned mesh node {node_names[ni]!r} must have identity local & world transform")
        n_base = node_names[ni].split(".")[0]
        m_base = all_mesh_names[m_idx]
        if n_base != m_base:
            raise ValueError(f"GLB {glb_path} mesh node {n_base!r} disagrees with mesh name {m_base!r}")
        mesh_to_node_idx[m_idx] = ni
        referenced_mesh_names.append(m_base)
    if len(mesh_to_node_idx) != mesh_count:
        raise ValueError(f"GLB {glb_path} contains unreferenced mesh(es) ({len(mesh_to_node_idx)}/{mesh_count})")

    has_hair_material_or_image = any(
        isinstance(m, dict) and "hair" in str(m.get("name", "")).lower() for m in materials
    ) or any(
        isinstance(im, dict) and "hair" in str(im.get("name", "")).lower() for im in images
    )
    has_hair_nodes_or_bones = any(
        nb == "Hair" or nb.startswith("HairGen") for nb in (nm.split(".")[0] for nm in node_names)
    )

    used_pos_accessors: set[int] = set()
    used_pos_sha256: set[str] = set()
    used_eff_pos_sha256: set[str] = set()
    global_seen_3d_tris: set[tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]] = set()
    mesh_info: dict[str, dict[str, Any]] = {}
    control_max_disp: dict[str, float] = {}
    morph_target_map: dict[str, str] = {}
    world_pts_all: list[np.ndarray] = []

    for mi, m in enumerate(meshes):
        m_base = all_mesh_names[mi]
        prims = m.get("primitives")
        if not isinstance(prims, list) or len(prims) == 0:
            raise ValueError(f"GLB {glb_path} mesh {m_base!r} has zero primitives")
        mesh_node_idx = mesh_to_node_idx[mi]
        mesh_node = nodes[mesh_node_idx]
        mesh_tris = 0
        mesh_pts_list: list[np.ndarray] = []
        mesh_tris_list: list[np.ndarray] = []
        mesh_active_jnames: set[str] = set()
        prim_materials: list[dict[str, Any]] = []
        used_m_mats: set[int] = set()
        used_m_imgs: set[int] = set()
        v_cursor = 0

        # Validate mesh-level targetNames contract once per mesh.
        first_tgt_count: int | None = None
        extras = m.get("extras")
        raw_tnames = extras.get("targetNames") if isinstance(extras, dict) else None
        mesh_target_names: list[str] = []
        if m_base in ("Hair", "Body"):
            if m.get("weights") is not None or mesh_node.get("weights") is not None:
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} cannot declare morph weights")
            if raw_tnames not in (None, []):
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} cannot declare morph targetNames")
        elif m_base in EXPECTED_HEAD_PART_MORPH_TARGETS:
            exp_tn = EXPECTED_HEAD_PART_MORPH_TARGETS[m_base]
            if (
                not isinstance(raw_tnames, list)
                or len(raw_tnames) != len(exp_tn)
                or not all(isinstance(tn, str) and tn.strip() for tn in raw_tnames)
                or len(set(raw_tnames)) != len(raw_tnames)
                or set(raw_tnames) != set(exp_tn)
            ):
                raise ValueError(
                    f"GLB {glb_path} mesh {m_base!r} morph targetNames={raw_tnames!r} do not match canonical set {exp_tn!r}"
                )
            mesh_target_names = [str(tn) for tn in raw_tnames]
            for t_i, t_name in enumerate(mesh_target_names):
                morph_target_map[f"{mi}:{t_i}"] = t_name

        mesh_vid_list: list[np.ndarray] = []
        mesh_neck01_w_list: list[np.ndarray] = []
        mesh_neck_w_list: list[np.ndarray] = []
        mesh_gaze_front: dict[str, np.ndarray] | None = None
        expected_vid_attr: str | None = (
            "_TB_VID"
            if m_base == "Body"
            else ("_TH_VID" if m_base in ("Skin", "Eye_L", "Eye_R", "Eyebrow_Eyelash", "Oral", "Hair") else None)
        )
        root_joint_idx = joint_names.index("root") if "root" in joint_names else -1
        neck01_joint_idx = joint_names.index("neck_01") if "neck_01" in joint_names else -1
        neck_joint_idx = joint_names.index("neck") if "neck" in joint_names else -1

        for pr_i, pr in enumerate(prims):
            if not isinstance(pr, dict):
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} primitive[{pr_i}] must be an object")
            mode = pr.get("mode", 4)
            if not _is_strict_int(mode) or mode != 4:
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} primitive[{pr_i}] must use TRIANGLES mode=4")
            attrs = pr.get("attributes")
            if not isinstance(attrs, dict):
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} primitive[{pr_i}] missing attributes")
            for req_attr in ("POSITION", "NORMAL", "TEXCOORD_0", "JOINTS_0", "WEIGHTS_0"):
                if req_attr not in attrs:
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} primitive[{pr_i}] missing attribute {req_attr!r}")
            if expected_vid_attr is not None and expected_vid_attr not in attrs:
                raise ValueError(
                    f"GLB {glb_path} mesh {m_base!r} primitive[{pr_i}] missing required attribute {expected_vid_attr!r}"
                )

            pos_acc, pos_arr = _read_validated_accessor(
                attrs.get("POSITION"), allowed_ctypes=(5126,), expected_type="VEC3", allowed_targets=(34962,)
            )
            v_cnt = int(pos_acc["count"])
            if v_cnt < 3:
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} primitive[{pr_i}] has fewer than 3 vertices")
            pos_i = int(attrs["POSITION"])
            pos_sha = hashlib.sha256(np.ascontiguousarray(pos_arr).tobytes()).hexdigest()
            if pos_i in used_pos_accessors or pos_sha in used_pos_sha256:
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} primitive[{pr_i}] reuses duplicate POSITION data")
            used_pos_accessors.add(pos_i)
            used_pos_sha256.add(pos_sha)

            decoded_attrs: dict[str, np.ndarray] = {"POSITION": pos_arr}
            weight_ctypes: dict[int, int] = {}
            weight_raw_ints: dict[int, np.ndarray] = {}
            for ak, ai_val in attrs.items():
                if ak == "POSITION":
                    continue
                if ak == "NORMAL":
                    _, arr_a = _read_validated_accessor(
                        ai_val,
                        allowed_ctypes=(5126,),
                        expected_type="VEC3",
                        expected_count=v_cnt,
                        allowed_targets=(34962,),
                    )
                elif ak == "TANGENT":
                    _, arr_a = _read_validated_accessor(
                        ai_val,
                        allowed_ctypes=(5126,),
                        expected_type="VEC4",
                        expected_count=v_cnt,
                        allowed_targets=(34962,),
                    )
                elif ak.startswith("TEXCOORD_") and ak.split("_", 1)[1].isdigit():
                    _, arr_a = _read_validated_accessor(
                        ai_val,
                        allowed_ctypes=(5126, 5121, 5123),
                        expected_type="VEC2",
                        expected_count=v_cnt,
                        allow_normalized=True,
                        require_normalized_for_ints=True,
                        allowed_targets=(34962,),
                    )
                elif ak.startswith("JOINTS_") and ak.split("_", 1)[1].isdigit():
                    _, arr_a = _read_validated_accessor(
                        ai_val,
                        allowed_ctypes=(5121, 5123),
                        expected_type="VEC4",
                        expected_count=v_cnt,
                        allowed_targets=(34962,),
                    )
                elif ak.startswith("WEIGHTS_") and ak.split("_", 1)[1].isdigit():
                    w_acc_m, arr_raw_w = _read_validated_accessor(
                        ai_val,
                        allowed_ctypes=(5126, 5121, 5123),
                        expected_type="VEC4",
                        expected_count=v_cnt,
                        allow_normalized=True,
                        require_normalized_for_ints=True,
                        scale_normalized=False,
                        allowed_targets=(34962,),
                    )
                    w_ct = int(w_acc_m["componentType"])
                    s_num = int(ak.split("_", 1)[1])
                    weight_ctypes[s_num] = w_ct
                    if w_ct == 5121:
                        weight_raw_ints[s_num] = arr_raw_w.astype(np.int64)
                        arr_a = arr_raw_w.astype(np.float64) / 255.0
                    elif w_ct == 5123:
                        weight_raw_ints[s_num] = arr_raw_w.astype(np.int64)
                        arr_a = arr_raw_w.astype(np.float64) / 65535.0
                    else:
                        arr_a = arr_raw_w.astype(np.float64)
                elif ak in ("_TH_VID", "_TB_VID"):
                    _, arr_a = _read_validated_accessor(
                        ai_val,
                        allowed_ctypes=(5126,),
                        expected_type="SCALAR",
                        expected_count=v_cnt,
                        allowed_targets=(34962,),
                    )
                else:
                    raise ValueError(
                        f"GLB {glb_path} mesh {m_base!r} primitive[{pr_i}] carries forbidden or unsupported attribute {ak!r}"
                    )
                decoded_attrs[ak] = arr_a

            if "indices" not in pr or pr["indices"] is None:
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} primitive[{pr_i}] missing required indices accessor")
            idx_acc, idx_raw = _read_validated_accessor(
                pr["indices"],
                allowed_ctypes=(5121, 5123, 5125),
                expected_type="SCALAR",
                forbid_stride=True,
                allowed_targets=(34963,),
            )
            i_cnt = int(idx_acc["count"])
            if i_cnt < 3 or (i_cnt % 3) != 0:
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} primitive[{pr_i}] invalid index count {i_cnt}")
            idx_arr = idx_raw.astype(np.int64)
            if int(idx_arr.min()) < 0 or int(idx_arr.max()) >= v_cnt:
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} primitive[{pr_i}] index out of vertex bounds")
            ref_v = np.unique(idx_arr)
            if len(ref_v) != v_cnt:
                raise ValueError(
                    f"GLB {glb_path} mesh {m_base!r} primitive[{pr_i}] contains {v_cnt - len(ref_v)} unreferenced decoy vertices"
                )
            prim_tris_arr = idx_arr.reshape(-1, 3)

            targets = pr.get("targets", [])
            if not isinstance(targets, list):
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} primitive[{pr_i}] targets must be a list")
            if first_tgt_count is None:
                first_tgt_count = len(targets)
            elif len(targets) != first_tgt_count:
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} inconsistent target counts across primitives")
            if m_base in ("Hair", "Body"):
                if len(targets) != 0:
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} must have 0 morph targets, got {len(targets)}")
            elif m_base in EXPECTED_HEAD_PART_MORPH_TARGETS:
                if len(targets) != len(mesh_target_names):
                    raise ValueError(
                        f"GLB {glb_path} mesh {m_base!r} has {len(targets)} targets != {len(mesh_target_names)} targetNames"
                    )
            elif len(targets) > 0:
                if (
                    not isinstance(raw_tnames, list)
                    or len(raw_tnames) != len(targets)
                    or not all(isinstance(tn, str) and tn in CANONICAL_HEAD_CONTROLS_18 for tn in raw_tnames)
                    or len(set(raw_tnames)) != len(raw_tnames)
                ):
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} has non-canonical morph targetNames={raw_tnames!r}")
                mesh_target_names = [str(tn) for tn in raw_tnames]

            eff_weights: list[float] = [0.0] * len(targets)
            for w_src in (m.get("weights"), mesh_node.get("weights")):
                if w_src is not None:
                    if not isinstance(w_src, list) or len(w_src) != len(targets) or not all(_is_finite_num(w) for w in w_src):
                        raise ValueError(f"GLB {glb_path} mesh {m_base!r} has malformed morph weights")
                    eff_weights = [float(w) for w in w_src]
                    if any(abs(w) > 1.0e-7 for w in eff_weights):
                        raise ValueError(f"GLB {glb_path} mesh {m_base!r} has non-zero default morph weight")

            pos_morphed = pos_arr.astype(np.float64).copy()
            target_delta_shas: set[str] = set()
            ref_deltas_list: list[np.ndarray] = []
            named_deltas_pb: dict[str, np.ndarray] = {}
            for ti, tgt in enumerate(targets):
                if not isinstance(tgt, dict) or "POSITION" not in tgt:
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} morph target[{ti}] missing POSITION")
                delta_pos_arr: np.ndarray | None = None
                for tak, tai in tgt.items():
                    if tak in ("POSITION", "NORMAL"):
                        _, t_arr = _read_validated_accessor(
                            tai,
                            allowed_ctypes=(5126,),
                            expected_type="VEC3",
                            expected_count=v_cnt,
                            allow_sparse=True,
                            allowed_targets=(34962,),
                        )
                    else:
                        _, t_arr = _read_validated_accessor(
                            tai, expected_count=v_cnt, allow_sparse=True, allowed_targets=(34962,)
                        )
                    if tak == "POSITION":
                        delta_pos_arr = t_arr.astype(np.float64)
                        if ti < len(eff_weights) and eff_weights[ti] != 0.0:
                            pos_morphed += eff_weights[ti] * delta_pos_arr
                assert delta_pos_arr is not None
                ref_delta = delta_pos_arr[ref_v]
                t_max_disp = float(np.linalg.norm(ref_delta, axis=1).max())
                if t_max_disp < 1.0e-4:
                    t_label = mesh_target_names[ti] if ti < len(mesh_target_names) else f"target[{ti}]"
                    raise ValueError(
                        f"GLB {glb_path} mesh {m_base!r} morph {t_label!r} has degenerate max displacement {t_max_disp:.6e}m"
                    )
                # Quantize to int64 microns so IEEE-754 +0.0/-0.0 share identical bytes.
                q_delta = np.rint(ref_delta * 1.0e6).astype(np.int64)
                d_sha = hashlib.sha256(np.ascontiguousarray(q_delta).tobytes()).hexdigest()
                if d_sha in target_delta_shas:
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} duplicates identical morph POSITION delta at target[{ti}]")
                for prev_d in ref_deltas_list:
                    if float(np.linalg.norm(ref_delta - prev_d, axis=1).max()) < 1.0e-4:
                        raise ValueError(
                            f"GLB {glb_path} mesh {m_base!r} has numerically indistinguishable morph targets at target[{ti}]"
                        )
                target_delta_shas.add(d_sha)
                ref_deltas_list.append(ref_delta)
                if ti < len(mesh_target_names):
                    t_name = mesh_target_names[ti]
                    control_max_disp[t_name] = max(control_max_disp.get(t_name, 0.0), t_max_disp)
                    named_deltas_pb[t_name] = np.column_stack(
                        [ref_delta[:, 0], -ref_delta[:, 2], ref_delta[:, 1]]
                    )
            if not np.all(np.isfinite(pos_morphed)):
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} produced non-finite morphed positions")

            # Evaluate Khronos glTF 2.0 §3.7.3.2 skinned world positions (ignoring mesh node transform) and exact weight sums.
            joint_sets = sorted(
                int(k.split("_", 1)[1]) for k in decoded_attrs if k.startswith("JOINTS_") and k.split("_", 1)[1].isdigit()
            )
            weight_sets = sorted(
                int(k.split("_", 1)[1]) for k in decoded_attrs if k.startswith("WEIGHTS_") and k.split("_", 1)[1].isdigit()
            )
            if not joint_sets or joint_sets != weight_sets or joint_sets != list(range(len(joint_sets))):
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} has unpaired or non-contiguous JOINTS/WEIGHTS sets")
            w_ct_set = {weight_ctypes[s_idx] for s_idx in joint_sets}
            if len(w_ct_set) != 1:
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} mixes heterogeneous WEIGHTS componentTypes {w_ct_set}")
            prim_w_ct = next(iter(w_ct_set))
            n_joints = len(joint_names)
            total_w = np.zeros((v_cnt,), dtype=np.float64)
            total_int_w = np.zeros((v_cnt,), dtype=np.int64) if prim_w_ct in (5121, 5123) else None
            neck01_w_acc = np.zeros((v_cnt,), dtype=np.float64)
            neck_w_acc = np.zeros((v_cnt,), dtype=np.float64)
            pw = np.zeros((v_cnt, 3), dtype=np.float64)
            pos_h = np.concatenate([pos_morphed, np.ones((v_cnt, 1), dtype=np.float64)], axis=1)
            for s_idx in joint_sets:
                j_arr = decoded_attrs[f"JOINTS_{s_idx}"].astype(np.int64)
                w_arr = decoded_attrs[f"WEIGHTS_{s_idx}"].astype(np.float64)
                if int(j_arr.min()) < 0 or int(j_arr.max()) >= n_joints or float(w_arr.min()) < -1.0e-6:
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} has out-of-range joint index or negative weight")
                total_w += w_arr.sum(axis=1)
                if total_int_w is not None:
                    total_int_w += weight_raw_ints[s_idx].sum(axis=1)
                if root_joint_idx >= 0 and np.any((j_arr == root_joint_idx) & (w_arr > 1.0e-6)):
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} assigns non-zero skin weight to weightless 'root' bone")
                if neck01_joint_idx >= 0:
                    neck01_w_acc += np.sum(np.where(j_arr == neck01_joint_idx, w_arr, 0.0), axis=1)
                if neck_joint_idx >= 0:
                    neck_w_acc += np.sum(np.where(j_arr == neck_joint_idx, w_arr, 0.0), axis=1)
                m_v = skin_jmats[j_arr]
                pw += np.einsum("vk,vkij,vj->vi", w_arr, m_v, pos_h)[:, :3]
                j_ref = j_arr[ref_v]
                w_ref = w_arr[ref_v]
                for k_slot in range(4):
                    mask = w_ref[:, k_slot] > 1.0e-4
                    if np.any(mask):
                        for ji_u in np.unique(j_ref[mask, k_slot]):
                            mesh_active_jnames.add(joint_names[int(ji_u)])
            if not np.all(np.isfinite(pw)):
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} produced non-finite skinned positions")
            if prim_w_ct == 5121:
                assert total_int_w is not None
                if not bool(np.all(total_int_w[ref_v] == 255)):
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} UINT8 skin weights must sum to exactly 255")
            elif prim_w_ct == 5123:
                assert total_int_w is not None
                if not bool(np.all(total_int_w[ref_v] == 65535)):
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} UINT16 skin weights must sum to exactly 65535")
            elif float(np.max(np.abs(total_w[ref_v] - 1.0))) > 1.0e-4:
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} FLOAT skin weights violate 1e-4 unit sum tolerance")

            pb = np.column_stack([pw[:, 0], -pw[:, 2], pw[:, 1]])
            pb_ref = pb[ref_v]

            # Enforce per-triangle and 3D-surface-weighted UV coverage on every TEXCOORD attribute.
            tri_area_3d = 0.5 * np.linalg.norm(
                np.cross(
                    pb[prim_tris_arr[:, 1]] - pb[prim_tris_arr[:, 0]],
                    pb[prim_tris_arr[:, 2]] - pb[prim_tris_arr[:, 0]],
                ),
                axis=1,
            )
            total_area_3d = float(tri_area_3d.sum())
            for ak, uv_raw in decoded_attrs.items():
                if not ak.startswith("TEXCOORD_"):
                    continue
                uv_f = uv_raw.astype(np.float64)
                if not np.all(np.isfinite(uv_f)):
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} {ak} contains non-finite UVs")
                uv_ref = uv_f[ref_v]
                uv_span = uv_ref.max(axis=0) - uv_ref.min(axis=0)
                du1 = uv_f[prim_tris_arr[:, 1]] - uv_f[prim_tris_arr[:, 0]]
                du2 = uv_f[prim_tris_arr[:, 2]] - uv_f[prim_tris_arr[:, 0]]
                uv_tri_area = 0.5 * np.abs(du1[:, 0] * du2[:, 1] - du1[:, 1] * du2[:, 0])
                uv_area = float(uv_tri_area.sum())
                pos_uv_mask = uv_tri_area > 1.0e-8
                pos_tri_frac = float(np.mean(pos_uv_mask))
                surf_uv_frac = float(tri_area_3d[pos_uv_mask].sum() / max(total_area_3d, 1.0e-18))
                if (
                    not bool(np.all(uv_span >= 0.05))
                    or uv_area < 1.0e-3
                    or pos_tri_frac < 0.90
                    or surf_uv_frac < 0.95
                ):
                    raise ValueError(
                        f"GLB {glb_path} mesh {m_base!r} {ak} has degenerate UV coverage "
                        f"(span={uv_span.tolist()}, area={uv_area:.6f}, pos_tri={pos_tri_frac:.4f}, surf={surf_uv_frac:.4f})"
                    )
                if m_base in ("Skin", "Body"):
                    q_uv = np.rint(uv_ref * 1.0e5).astype(np.int64)
                    uniq_uv_frac = float(len(np.unique(q_uv, axis=0)) / len(uv_ref))
                    if uniq_uv_frac < 0.50:
                        raise ValueError(
                            f"GLB {glb_path} mesh {m_base!r} {ak} has collapsed UV vertex distribution ({uniq_uv_frac:.4f})"
                        )

            # Verify directional gaze semantics and bilateral facial morph semantics.
            if m_base in ("Eye_L", "Eye_R") and {"LookLeft", "LookRight", "LookUp", "LookDown"}.issubset(named_deltas_pb):
                if (
                    float(np.sum(named_deltas_pb["LookLeft"] * named_deltas_pb["LookRight"])) >= -1.0e-4
                    or float(np.sum(named_deltas_pb["LookUp"] * named_deltas_pb["LookDown"])) >= -1.0e-4
                ):
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} paired gaze morph controls are not directionally opposite")
                front_mask = pb_ref[:, 1] < float(0.5 * (pb_ref[:, 1].min() + pb_ref[:, 1].max()))
                if int(np.sum(front_mask)) < 8:
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} lacks front-hemisphere vertices for gaze validation")
                m_ll = named_deltas_pb["LookLeft"][front_mask].mean(axis=0)
                m_lr = named_deltas_pb["LookRight"][front_mask].mean(axis=0)
                m_lu = named_deltas_pb["LookUp"][front_mask].mean(axis=0)
                m_ld = named_deltas_pb["LookDown"][front_mask].mean(axis=0)
                if (
                    float(m_ll[0]) < 1.0e-3
                    or abs(float(m_ll[0])) < 2.0 * abs(float(m_ll[2]))
                    or float(m_lr[0]) > -1.0e-3
                    or abs(float(m_lr[0])) < 2.0 * abs(float(m_lr[2]))
                    or float(m_lu[2]) < 1.0e-3
                    or abs(float(m_lu[2])) < 2.0 * abs(float(m_lu[0]))
                    or float(m_ld[2]) > -1.0e-3
                    or abs(float(m_ld[2])) < 2.0 * abs(float(m_ld[0]))
                ):
                    raise ValueError(
                        f"GLB {glb_path} mesh {m_base!r} gaze controls violate canonical directional semantics"
                    )
                mesh_gaze_front = {
                    "LookLeft": m_ll,
                    "LookRight": m_lr,
                    "LookUp": m_lu,
                    "LookDown": m_ld,
                }
            if m_base == "Skin" and {"Blink_L", "Blink_R", "Smile_L", "Smile_R"}.issubset(named_deltas_pb):
                pos_x = pb_ref[:, 0] > 0.005
                neg_x = pb_ref[:, 0] < -0.005
                if not (np.any(pos_x) and np.any(neg_x)):
                    raise ValueError(f"GLB {glb_path} Skin mesh lacks bilateral +X/-X vertices")
                for l_nm, r_nm, ratio in (("Blink_L", "Blink_R", 2.5), ("Smile_L", "Smile_R", 2.0)):
                    dl = np.linalg.norm(named_deltas_pb[l_nm], axis=1)
                    dr = np.linalg.norm(named_deltas_pb[r_nm], axis=1)
                    if (
                        float(dl[pos_x].max()) <= ratio * float(dl[neg_x].max())
                        or float(dr[neg_x].max()) <= ratio * float(dr[pos_x].max())
                    ):
                        raise ValueError(
                            f"GLB {glb_path} Skin morph pair ({l_nm}, {r_nm}) violates bilateral hemisphere dominance"
                        )

            eff_sha = hashlib.sha256(np.ascontiguousarray(np.rint(pb_ref * 1.0e6).astype(np.int64)).tobytes()).hexdigest()
            if eff_sha in used_eff_pos_sha256:
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} reuses duplicate effective skinned geometry")
            used_eff_pos_sha256.add(eff_sha)
            world_pts_all.append(pb_ref)
            mesh_pts_list.append(pb)
            mesh_tris_list.append(prim_tris_arr + v_cursor)
            if expected_vid_attr is not None:
                vids_f = decoded_attrs[expected_vid_attr].astype(np.float64)
                vids_i = np.rint(vids_f).astype(np.int64)
                if float(np.max(np.abs(vids_f - vids_i))) > 1.0e-5 or int(vids_i.min()) < 0:
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} {expected_vid_attr} must contain non-negative integer IDs")
                mesh_vid_list.append(vids_i)
            mesh_neck01_w_list.append(neck01_w_acc)
            mesh_neck_w_list.append(neck_w_acc)
            v_cursor += v_cnt
            mesh_tris += int(len(prim_tris_arr))

            mat_i = pr.get("material")
            if not _is_strict_int(mat_i) or not (0 <= mat_i < len(materials)) or not isinstance(materials[mat_i], dict):
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} primitive[{pr_i}] has invalid material index {mat_i!r}")
            mat = materials[mat_i]
            mat_exts = mat.get("extensions", {})
            if not isinstance(mat_exts, dict) or not set(mat_exts.keys()).issubset(allowed_extensions):
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} material[{mat_i}] uses unsupported extensions")
            alpha_mode = mat.get("alphaMode", "OPAQUE")
            if m_base in ("Skin", "Body", "Eye_L", "Eye_R", "Oral"):
                if alpha_mode != "OPAQUE":
                    raise ValueError(f"GLB {glb_path} opaque mesh {m_base!r} cannot use alphaMode={alpha_mode!r}")
            elif alpha_mode not in ("OPAQUE", "MASK", "BLEND"):
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} has invalid alphaMode={alpha_mode!r}")
            elif alpha_mode == "MASK":
                ac = mat.get("alphaCutoff", 0.5)
                if not _is_finite_num(ac) or not (0.0 < float(ac) < 1.0):
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} has invalid alphaCutoff={ac!r}")
            used_m_mats.add(mat_i)
            pbr = mat.get("pbrMetallicRoughness")
            if not isinstance(pbr, dict) or not isinstance(pbr.get("baseColorTexture"), dict):
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} material[{mat_i}] missing baseColorTexture")
            if "baseColorFactor" in pbr:
                bcf = pbr["baseColorFactor"]
                if (
                    not isinstance(bcf, list)
                    or len(bcf) != 4
                    or not all(_is_finite_num(c) and 0.0 <= float(c) <= 1.0 for c in bcf)
                    or min(float(bcf[0]), float(bcf[1]), float(bcf[2])) < 0.25
                    or float(bcf[3]) < 0.95
                ):
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} material[{mat_i}] has degenerate baseColorFactor={bcf!r}")
                if m_base in ("Skin", "Body") and not all(0.95 <= float(c) <= 1.0 for c in bcf):
                    raise ValueError(
                        f"GLB {glb_path} mesh {m_base!r} material[{mat_i}] carries tinted baseColorFactor={bcf!r}"
                    )

            if "KHR_materials_specular" in mat_exts:
                spec_ext = mat_exts["KHR_materials_specular"]
                if not isinstance(spec_ext, dict):
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} material[{mat_i}] malformed KHR_materials_specular")
                if "specularTexture" in spec_ext or "specularColorTexture" in spec_ext:
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} material[{mat_i}] unsupported specular texture override")
                if "specularFactor" in spec_ext:
                    sf_v = spec_ext["specularFactor"]
                    if not _is_finite_num(sf_v) or not (0.0 <= float(sf_v) <= 1.0):
                        raise ValueError(f"GLB {glb_path} mesh {m_base!r} material[{mat_i}] invalid specularFactor={sf_v!r}")
                if "specularColorFactor" in spec_ext:
                    scf_v = spec_ext["specularColorFactor"]
                    if not isinstance(scf_v, list) or len(scf_v) != 3 or not all(_is_finite_num(c) and 0.0 <= float(c) <= 1.0 for c in scf_v):
                        raise ValueError(f"GLB {glb_path} mesh {m_base!r} material[{mat_i}] invalid specularColorFactor={scf_v!r}")

            if "metallicFactor" in pbr:
                mf_v = pbr["metallicFactor"]
                if not _is_finite_num(mf_v) or not (0.0 <= float(mf_v) <= 1.0):
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} material[{mat_i}] has invalid metallicFactor={mf_v!r}")
            if "roughnessFactor" in pbr:
                rf_v = pbr["roughnessFactor"]
                if not _is_finite_num(rf_v) or not (0.0 <= float(rf_v) <= 1.0):
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} material[{mat_i}] has invalid roughnessFactor={rf_v!r}")
            if "emissiveFactor" in mat:
                ef_v = mat["emissiveFactor"]
                if not isinstance(ef_v, list) or len(ef_v) != 3 or not all(_is_finite_num(c) and 0.0 <= float(c) <= 1.0 for c in ef_v):
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} material[{mat_i}] has invalid emissiveFactor={ef_v!r}")
            if isinstance(mat.get("normalTexture"), dict) and "scale" in mat["normalTexture"]:
                ns_v = mat["normalTexture"]["scale"]
                if not _is_finite_num(ns_v) or not (0.05 <= float(ns_v) <= 2.0):
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} material[{mat_i}] has invalid normalTexture.scale={ns_v!r}")
            if isinstance(mat.get("occlusionTexture"), dict) and "strength" in mat["occlusionTexture"]:
                os_v = mat["occlusionTexture"]["strength"]
                if not _is_finite_num(os_v) or not (0.05 <= float(os_v) <= 1.0):
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} material[{mat_i}] has invalid occlusionTexture.strength={os_v!r}")

            eff_metallic = float(pbr.get("metallicFactor", 1.0))
            eff_roughness = float(pbr.get("roughnessFactor", 1.0))
            eff_emissive_max = max(float(c) for c in mat.get("emissiveFactor", [0.0, 0.0, 0.0]))
            if m_base == "Skin":
                if (
                    mat.get("emissiveTexture") is not None
                    or eff_emissive_max > 1.0e-6
                    or pbr.get("metallicRoughnessTexture") is not None
                    or eff_metallic > 0.1
                    or eff_roughness < 0.1
                ):
                    raise ValueError(f"GLB {glb_path} Skin material[{mat_i}] carries forbidden shading factor or texture override")

            def _validate_tex_slot(tinfo: Any, slot_label: str) -> tuple[int, int]:
                if not isinstance(tinfo, dict):
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} {slot_label} must be an object")
                if "extensions" in tinfo:
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} {slot_label} carries unsupported textureInfo extensions")
                t_idx = tinfo.get("index")
                if not _is_strict_int(t_idx) or not (0 <= t_idx < len(textures)) or not isinstance(textures[t_idx], dict):
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} {slot_label} invalid texture index {t_idx!r}")
                tc_i = tinfo.get("texCoord", 0)
                if not _is_strict_int(tc_i) or tc_i < 0 or f"TEXCOORD_{tc_i}" not in decoded_attrs:
                    raise ValueError(
                        f"GLB {glb_path} mesh {m_base!r} {slot_label} references missing attribute TEXCOORD_{tc_i}"
                    )
                tx_obj = textures[t_idx]
                if "sampler" in tx_obj:
                    sp_i = tx_obj["sampler"]
                    if not _is_strict_int(sp_i) or not (0 <= sp_i < len(samplers)):
                        raise ValueError(f"GLB {glb_path} texture[{t_idx}] invalid sampler index {sp_i!r}")
                im_i = tx_obj.get("source")
                if not _is_strict_int(im_i) or not (0 <= im_i < len(images)):
                    raise ValueError(f"GLB {glb_path} texture[{t_idx}] invalid image source {im_i!r}")
                used_m_imgs.add(im_i)
                return t_idx, im_i

            bc_tex_i, bc_img_i = _validate_tex_slot(pbr["baseColorTexture"], "baseColorTexture")
            slot_img_shas: dict[str, str | None] = {
                "metallicRoughnessTexture": None,
                "normalTexture": None,
                "occlusionTexture": None,
                "emissiveTexture": None,
            }
            for extra_slot_name, extra_tinfo in (
                ("metallicRoughnessTexture", pbr.get("metallicRoughnessTexture")),
                ("normalTexture", mat.get("normalTexture")),
                ("occlusionTexture", mat.get("occlusionTexture")),
                ("emissiveTexture", mat.get("emissiveTexture")),
            ):
                if extra_tinfo is not None:
                    _, ex_img_i = _validate_tex_slot(extra_tinfo, extra_slot_name)
                    slot_img_shas[extra_slot_name] = image_shas[ex_img_i]

            prim_materials.append(
                {
                    "mat_idx": mat_i,
                    "mat_name": str(mat.get("name", "")),
                    "has_emissive": mat.get("emissiveTexture") is not None,
                    "emissive_factor_max": eff_emissive_max,
                    "metallic_factor": eff_metallic,
                    "roughness_factor": eff_roughness,
                    "base_color_tex_idx": bc_tex_i,
                    "base_color_img_idx": bc_img_i,
                    "base_color_img_name": str(images[bc_img_i].get("name", "")),
                    "base_color_img_sha256": image_shas[bc_img_i],
                    "mr_img_sha256": slot_img_shas["metallicRoughnessTexture"],
                    "normal_img_sha256": slot_img_shas["normalTexture"],
                    "occlusion_img_sha256": slot_img_shas["occlusionTexture"],
                    "emissive_img_sha256": slot_img_shas["emissiveTexture"],
                }
            )

        # Welded manifold topology, non-degeneracy, global 3D triangle disjointness, and per-component bounds.
        all_pb = np.vstack(mesh_pts_list)
        all_t = np.vstack(mesh_tris_list)
        if np.any((all_t[:, 0] == all_t[:, 1]) | (all_t[:, 1] == all_t[:, 2]) | (all_t[:, 0] == all_t[:, 2])):
            raise ValueError(f"GLB {glb_path} mesh {m_base!r} contains degenerate index triangle")
        used_all_v = np.unique(all_t)
        uniq_pts, inv = np.unique(np.round(all_pb, 6), axis=0, return_inverse=True)
        wtris = inv[all_t]
        if np.any((wtris[:, 0] == wtris[:, 1]) | (wtris[:, 1] == wtris[:, 2]) | (wtris[:, 0] == wtris[:, 2])):
            raise ValueError(f"GLB {glb_path} mesh {m_base!r} contains welded degenerate triangle")
        e1 = all_pb[all_t[:, 1]] - all_pb[all_t[:, 0]]
        e2 = all_pb[all_t[:, 2]] - all_pb[all_t[:, 0]]
        if float(np.min(np.linalg.norm(np.cross(e1, e2), axis=1))) <= 1.0e-12:
            raise ValueError(f"GLB {glb_path} mesh {m_base!r} contains zero-area triangle")
        sorted_w = np.sort(wtris, axis=1)
        if len(np.unique(sorted_w, axis=0)) != len(wtris):
            raise ValueError(f"GLB {glb_path} mesh {m_base!r} contains duplicate welded triangles")

        q_pts = np.rint(uniq_pts * 1.0e5).astype(np.int64)
        q_list = [tuple(int(c) for c in row) for row in q_pts.tolist()]
        mesh_3d_keys = [
            tuple(sorted((q_list[int(a)], q_list[int(b)], q_list[int(c)]))) for a, b, c in wtris.tolist()
        ]
        mesh_3d_set = set(mesh_3d_keys)
        if len(mesh_3d_set) != len(wtris) or not global_seen_3d_tris.isdisjoint(mesh_3d_set):
            raise ValueError(f"GLB {glb_path} mesh {m_base!r} overlaps 3D triangles with another part")
        global_seen_3d_tris.update(mesh_3d_set)

        ec: dict[tuple[int, int], int] = {}
        dir_e: set[tuple[int, int]] = set()
        edge2t: dict[tuple[int, int], list[int]] = {}
        for ti, (a, b, c) in enumerate(wtris.tolist()):
            for u, v in ((a, b), (b, c), (c, a)):
                if (u, v) in dir_e:
                    raise ValueError(f"GLB {glb_path} mesh {m_base!r} has inconsistent triangle winding")
                dir_e.add((u, v))
                ek = (u, v) if u < v else (v, u)
                ec[ek] = ec.get(ek, 0) + 1
                edge2t.setdefault(ek, []).append(ti)
        nm_edges = sum(1 for cnt in ec.values() if cnt > 2)
        b_edges = sum(1 for cnt in ec.values() if cnt == 1)
        if nm_edges > 0:
            raise ValueError(f"GLB {glb_path} mesh {m_base!r} has {nm_edges} non-manifold edge(s)")

        n_t = len(wtris)
        adj: list[list[int]] = [[] for _ in range(n_t)]
        for tlist in edge2t.values():
            if len(tlist) == 2:
                t0, t1 = tlist
                adj[t0].append(t1)
                adj[t1].append(t0)
        visited = bytearray(n_t)
        comp_list: list[dict[str, Any]] = []
        for ti in range(n_t):
            if visited[ti]:
                continue
            st = [ti]
            visited[ti] = 1
            ctris: list[int] = []
            while st:
                cur_t = st.pop()
                ctris.append(cur_t)
                for nb in adj[cur_t]:
                    if not visited[nb]:
                        visited[nb] = 1
                        st.append(nb)
            cec: dict[tuple[int, int], int] = {}
            cverts: set[int] = set()
            for ct in ctris:
                a, b, c = wtris[ct]
                cverts.update((int(a), int(b), int(c)))
                for u, v in ((a, b), (b, c), (c, a)):
                    ek = (u, v) if u < v else (v, u)
                    cec[ek] = cec.get(ek, 0) + 1
            cb_edges = sum(1 for cnt in cec.values() if cnt == 1)
            c_pts = uniq_pts[sorted(cverts)]
            comp_list.append(
                {
                    "tris": len(ctris),
                    "b_edges": cb_edges,
                    "lo": c_pts.min(axis=0),
                    "hi": c_pts.max(axis=0),
                    "pts": c_pts,
                }
            )

        b_adj: dict[int, list[int]] = {}
        for (u, v), cnt in ec.items():
            if cnt == 1:
                b_adj.setdefault(u, []).append(v)
                b_adj.setdefault(v, []).append(u)
        b_vis: set[int] = set()
        boundary_loops: list[int] = []
        for u in b_adj:
            if u in b_vis:
                continue
            bst = [u]
            b_vis.add(u)
            blen_c = 0
            while bst:
                cu = bst.pop()
                blen_c += 1
                for nb in b_adj[cu]:
                    if nb not in b_vis:
                        b_vis.add(nb)
                        bst.append(nb)
            boundary_loops.append(blen_c)
        euler_chi = int(len(uniq_pts) - len(ec) + len(wtris))

        pb_by_vid: np.ndarray | None = None
        vid_unique_count = 0
        neck01_min_w_by_vid: np.ndarray | None = None
        neck_min_w_by_vid: np.ndarray | None = None
        all_vids_out: np.ndarray | None = None
        vid_tri_set: set[tuple[int, int, int]] | None = None
        vid_oriented_tri_set: set[tuple[int, int, int]] | None = None
        if expected_vid_attr is not None and mesh_vid_list:
            all_vids = np.concatenate(mesh_vid_list)
            all_vids_out = all_vids
            all_n01_w = np.concatenate(mesh_neck01_w_list)
            all_nk_w = np.concatenate(mesh_neck_w_list)
            u_vids = np.unique(all_vids)
            if len(u_vids) == 0 or int(u_vids[0]) != 0 or int(u_vids[-1]) != len(u_vids) - 1:
                raise ValueError(
                    f"GLB {glb_path} mesh {m_base!r} {expected_vid_attr} is not contiguous 0..V-1"
                )
            vid_unique_count = len(u_vids)
            pb_by_vid = np.zeros((vid_unique_count, 3), dtype=np.float64)
            seen_vid = np.zeros((vid_unique_count,), dtype=bool)
            neck01_min_w_by_vid = np.ones((vid_unique_count,), dtype=np.float64)
            neck_min_w_by_vid = np.ones((vid_unique_count,), dtype=np.float64)
            for idx_rec in range(len(all_vids)):
                vid_k = int(all_vids[idx_rec])
                if not seen_vid[vid_k]:
                    pb_by_vid[vid_k] = all_pb[idx_rec]
                    neck01_min_w_by_vid[vid_k] = float(all_n01_w[idx_rec])
                    neck_min_w_by_vid[vid_k] = float(all_nk_w[idx_rec])
                    seen_vid[vid_k] = True
                else:
                    if float(np.linalg.norm(pb_by_vid[vid_k] - all_pb[idx_rec])) > 1.0e-5:
                        raise ValueError(
                            f"GLB {glb_path} mesh {m_base!r} {expected_vid_attr}={vid_k} has inconsistent 3D Euclidean position across seam records"
                        )
                    if float(all_n01_w[idx_rec]) < neck01_min_w_by_vid[vid_k]:
                        neck01_min_w_by_vid[vid_k] = float(all_n01_w[idx_rec])
                    if float(all_nk_w[idx_rec]) < neck_min_w_by_vid[vid_k]:
                        neck_min_w_by_vid[vid_k] = float(all_nk_w[idx_rec])
            vid_tris = all_vids[all_t]
            if np.any(
                (vid_tris[:, 0] == vid_tris[:, 1])
                | (vid_tris[:, 1] == vid_tris[:, 2])
                | (vid_tris[:, 0] == vid_tris[:, 2])
            ):
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} contains degenerate {expected_vid_attr} triangle")
            vid_tri_set = {
                tuple(sorted((int(a), int(b), int(c)))) for a, b, c in vid_tris.tolist()
            }
            vid_oriented_tri_set = {
                _canon_oriented_tri(int(a), int(b), int(c)) for a, b, c in vid_tris.tolist()
            }
            if len(vid_tri_set) != len(all_t) or len(vid_oriented_tri_set) != len(all_t):
                raise ValueError(f"GLB {glb_path} mesh {m_base!r} contains duplicate {expected_vid_attr} triangles")

        ref_pb_all = all_pb[used_all_v]
        lo_p = ref_pb_all.min(axis=0)
        hi_p = ref_pb_all.max(axis=0)
        mesh_info[m_base] = {
            "mesh_index": mi,
            "node_index": mesh_node_idx,
            "tris": mesh_tris,
            "nm_edges": nm_edges,
            "b_edges": b_edges,
            "chi": euler_chi,
            "boundary_loops": sorted(boundary_loops),
            "comps": len(comp_list),
            "components": comp_list,
            "uniq_pts": uniq_pts,
            "all_pb": all_pb,
            "all_t": all_t,
            "lo": lo_p,
            "hi": hi_p,
            "center": 0.5 * (lo_p + hi_p),
            "active_joints": mesh_active_jnames,
            "target_names": mesh_target_names,
            "prim_materials": prim_materials,
            "used_mat_indices": used_m_mats,
            "used_img_indices": used_m_imgs,
            "vid_attr": expected_vid_attr,
            "vid_unique_count": vid_unique_count,
            "all_vids": all_vids_out,
            "pb_by_vid": pb_by_vid,
            "neck01_min_w_by_vid": neck01_min_w_by_vid,
            "neck_min_w_by_vid": neck_min_w_by_vid,
            "vid_tri_set": vid_tri_set,
            "vid_oriented_tri_set": vid_oriented_tri_set,
            "gaze_front_means": mesh_gaze_front,
        }

    if (
        "Eye_L" in mesh_info
        and "Eye_R" in mesh_info
        and mesh_info["Eye_L"]["gaze_front_means"]
        and mesh_info["Eye_R"]["gaze_front_means"]
    ):
        for g_ctrl in ("LookLeft", "LookRight", "LookUp", "LookDown"):
            vl = mesh_info["Eye_L"]["gaze_front_means"][g_ctrl]
            vr = mesh_info["Eye_R"]["gaze_front_means"][g_ctrl]
            nl = float(np.linalg.norm(vl))
            nr = float(np.linalg.norm(vr))
            cos_sim = float(np.dot(vl, vr) / max(nl * nr, 1.0e-18))
            mag_ratio = nl / max(nr, 1.0e-18)
            if cos_sim < 0.85 or not (0.5 <= mag_ratio <= 2.0):
                raise ValueError(
                    f"GLB {glb_path} binocular gaze {g_ctrl!r} diverges between Eye_L and Eye_R (cos={cos_sim:.4f})"
                )

    if "Body" in mesh_info:
        jset_all = set(joint_names)
        if not set(UE5_HUMANOID_BONES_54).issubset(jset_all):
            missing_b = sorted(set(UE5_HUMANOID_BONES_54) - jset_all)
            raise ValueError(f"GLB {glb_path} missing canonical 54-bone humanoid joints: {missing_b[:8]}")
        root_ni = raw_joints[joint_names.index("root")]
        root_wm = _node_world_mat(root_ni)
        if float(np.max(np.abs(root_wm - np.eye(4, dtype=np.float64)))) > 1.0e-4:
            raise ValueError(f"GLB {glb_path} humanoid 'root' joint must sit at world origin with identity orientation and unit scale")
        root_p_ni = parents.get(root_ni)
        if root_p_ni is not None:
            if (
                root_p_ni in raw_joint_set
                or parents.get(root_p_ni) is not None
                or float(np.max(np.abs(_node_world_mat(root_p_ni) - np.eye(4, dtype=np.float64)))) > 1.0e-4
            ):
                raise ValueError(f"GLB {glb_path} humanoid 'root' joint has invalid parent {node_names[root_p_ni]!r}")
        for jn in joint_names:
            if jn != "root" and "root" not in joint_ancestors[jn]:
                raise ValueError(f"GLB {glb_path} humanoid joint {jn!r} does not descend from 'root'")
        for bname, exp_p in UE5_HUMANOID_PARENTS.items():
            if exp_p is None:
                if joint_parent.get(bname) in jset_all:
                    raise ValueError(f"GLB {glb_path} humanoid 'root' cannot descend from another joint")
            elif joint_parent.get(bname) != exp_p:
                raise ValueError(
                    f"GLB {glb_path} humanoid joint {bname!r} parent={joint_parent.get(bname)!r} != {exp_p!r}"
                )
        req_body_active = {
            "pelvis",
            "spine_01",
            "spine_02",
            "spine_03",
            "neck_01",
            "clavicle_l",
            "clavicle_r",
            "upperarm_l",
            "upperarm_r",
            "lowerarm_l",
            "lowerarm_r",
            "hand_l",
            "hand_r",
            "thigh_l",
            "thigh_r",
            "calf_l",
            "calf_r",
            "foot_l",
            "foot_r",
        }
        missing_act = sorted(req_body_active - mesh_info["Body"]["active_joints"])
        if missing_act:
            raise ValueError(f"GLB {glb_path} Body mesh missing required multi-region active joints: {missing_act}")
    elif "Skin" in mesh_info:
        jset_all = set(joint_names)
        if not {"neck", "head", "eye.L", "eye.R"}.issubset(jset_all):
            raise ValueError(f"GLB {glb_path} head skeleton missing required canonical joints")
        if (
            joint_parent.get("neck") in jset_all
            or joint_parent.get("head") != "neck"
            or joint_parent.get("eye.L") != "head"
            or joint_parent.get("eye.R") != "head"
        ):
            raise ValueError(f"GLB {glb_path} head skeleton violates canonical neck->head->eye hierarchy")
        for jn in joint_names:
            if jn not in ("neck", "head") and "head" not in joint_ancestors[jn]:
                raise ValueError(f"GLB {glb_path} head joint {jn!r} does not descend from 'head'")

    anim_summaries: list[dict[str, Any]] = []
    if "animations" in doc:
        raw_anims = doc.get("animations")
        if not isinstance(raw_anims, list) or len(raw_anims) == 0:
            raise ValueError(f"GLB {glb_path} animations array must be a non-empty list when declared")
        for an_i, an in enumerate(raw_anims):
            if not isinstance(an, dict):
                raise ValueError(f"GLB {glb_path} animation[{an_i}] must be an object")
            a_samps = an.get("samplers")
            a_chans = an.get("channels")
            if not isinstance(a_samps, list) or not a_samps or not isinstance(a_chans, list) or not a_chans:
                raise ValueError(f"GLB {glb_path} animation[{an_i}] missing samplers or channels")
            parsed_samps: list[tuple[str, np.ndarray, Any]] = []
            for sp_i, sp in enumerate(a_samps):
                if not isinstance(sp, dict):
                    raise ValueError(f"GLB {glb_path} animation[{an_i}].sampler[{sp_i}] must be an object")
                interp = sp.get("interpolation", "LINEAR")
                if interp not in ("LINEAR", "STEP", "CUBICSPLINE"):
                    raise ValueError(f"GLB {glb_path} animation[{an_i}].sampler[{sp_i}] invalid interpolation={interp!r}")
                _, t_arr = _read_validated_accessor(
                    sp.get("input"),
                    allowed_ctypes=(5126,),
                    expected_type="SCALAR",
                    forbid_target=True,
                    forbid_stride=True,
                )
                t_f = t_arr.astype(np.float64).reshape(-1)
                if len(t_f) < 1 or float(t_f[0]) < -1.0e-5 or (len(t_f) > 1 and not bool(np.all(np.diff(t_f) > 1.0e-6))):
                    raise ValueError(f"GLB {glb_path} animation[{an_i}].sampler[{sp_i}] has non-increasing or duplicate timestamps")
                parsed_samps.append((interp, t_f, sp.get("output")))
            max_samples = 0
            max_dur = 0.0
            anim_joints: set[int] = set()
            moving_j_chans = 0
            seen_targets: set[tuple[int, str]] = set()
            for ch_i, ch in enumerate(a_chans):
                if not isinstance(ch, dict):
                    raise ValueError(f"GLB {glb_path} animation[{an_i}].channel[{ch_i}] must be an object")
                sp_idx = ch.get("sampler")
                tgt = ch.get("target")
                if (
                    not _is_strict_int(sp_idx)
                    or not (0 <= sp_idx < len(parsed_samps))
                    or not isinstance(tgt, dict)
                ):
                    raise ValueError(f"GLB {glb_path} animation[{an_i}].channel[{ch_i}] malformed sampler/target")
                t_node = tgt.get("node")
                t_path = tgt.get("path")
                if not _is_strict_int(t_node) or not (0 <= t_node < len(nodes)):
                    raise ValueError(f"GLB {glb_path} animation[{an_i}].channel[{ch_i}] invalid target node {t_node!r}")
                if t_path not in ("translation", "rotation", "scale", "weights"):
                    raise ValueError(f"GLB {glb_path} animation[{an_i}].channel[{ch_i}] invalid target path {t_path!r}")
                if (t_node, t_path) in seen_targets:
                    raise ValueError(
                        f"GLB {glb_path} animation[{an_i}] declares duplicate channel target ({node_names[t_node]!r}, {t_path!r})"
                    )
                seen_targets.add((t_node, t_path))
                interp, t_f, out_acc_i = parsed_samps[sp_idx]
                mul = 3 if interp == "CUBICSPLINE" else 1
                if t_path in ("translation", "scale"):
                    _, out_arr = _read_validated_accessor(
                        out_acc_i,
                        allowed_ctypes=(5126,),
                        expected_type="VEC3",
                        expected_count=len(t_f) * mul,
                        forbid_target=True,
                        forbid_stride=True,
                    )
                elif t_path == "rotation":
                    _, out_arr = _read_validated_accessor(
                        out_acc_i,
                        allowed_ctypes=(5126, 5120, 5121, 5122, 5123),
                        expected_type="VEC4",
                        expected_count=len(t_f) * mul,
                        allow_normalized=True,
                        require_normalized_for_ints=True,
                        forbid_target=True,
                        forbid_stride=True,
                    )
                else:
                    if "mesh" not in nodes[t_node]:
                        raise ValueError(f"GLB {glb_path} animation[{an_i}].channel[{ch_i}] weights target lacks mesh")
                    m_tgts = meshes[nodes[t_node]["mesh"]]["primitives"][0].get("targets", [])
                    if not m_tgts:
                        raise ValueError(f"GLB {glb_path} animation[{an_i}].channel[{ch_i}] weights target has 0 morphs")
                    _, out_arr = _read_validated_accessor(
                        out_acc_i,
                        allowed_ctypes=(5126, 5120, 5121, 5122, 5123),
                        expected_type="SCALAR",
                        expected_count=len(t_f) * mul * len(m_tgts),
                        allow_normalized=True,
                        require_normalized_for_ints=True,
                        forbid_target=True,
                        forbid_stride=True,
                    )
                out_f = out_arr.astype(np.float64)
                if not np.all(np.isfinite(out_f)):
                    raise ValueError(f"GLB {glb_path} animation[{an_i}].channel[{ch_i}] contains non-finite keyframes")
                val_f: np.ndarray | None = None
                q_norms: np.ndarray | None = None
                if t_path in ("translation", "scale"):
                    val_f = out_f.reshape(len(t_f), 3, 3)[:, 1, :] if interp == "CUBICSPLINE" else out_f.reshape(len(t_f), 3)
                    if t_path == "scale":
                        if float(np.max(np.abs(val_f - 1.0))) > 1.0e-3:
                            raise ValueError(
                                f"GLB {glb_path} animation[{an_i}].channel[{ch_i}] applies non-unit scale"
                            )
                        if interp == "CUBICSPLINE":
                            scale_tangents = out_f.reshape(len(t_f), 3, 3)[:, (0, 2), :]
                            if float(np.max(np.abs(scale_tangents))) > 1.0e-3:
                                raise ValueError(
                                    f"GLB {glb_path} animation[{an_i}].channel[{ch_i}] carries non-zero CUBICSPLINE scale tangents"
                                )
                elif t_path == "rotation":
                    val_f = out_f.reshape(len(t_f), 3, 4)[:, 1, :] if interp == "CUBICSPLINE" else out_f.reshape(len(t_f), 4)
                    q_norms = np.linalg.norm(val_f, axis=1)
                    if float(np.max(np.abs(q_norms - 1.0))) > 1.0e-3:
                        raise ValueError(
                            f"GLB {glb_path} animation[{an_i}].channel[{ch_i}] contains zero or non-unit rotation quaternion"
                        )
                max_samples = max(max_samples, int(len(t_f)))
                max_dur = max(max_dur, float(t_f[-1] - t_f[0]))
                if t_node in raw_joint_set:
                    anim_joints.add(t_node)
                    if len(t_f) >= 2 and val_f is not None:
                        if t_path == "rotation" and q_norms is not None:
                            q_u = val_f / q_norms[:, None]
                            dots = np.clip(np.abs(q_u @ q_u[0]), 0.0, 1.0)
                            if float((2.0 * np.arccos(dots)).max()) >= 0.087266:
                                moving_j_chans += 1
                        elif t_path == "translation":
                            if float(np.linalg.norm(val_f - val_f[0:1], axis=1).max()) >= 5.0e-3:
                                moving_j_chans += 1
            anim_summaries.append(
                {
                    "name": str(an.get("name", "")),
                    "channels": len(a_chans),
                    "max_samples": max_samples,
                    "duration_s": max_dur,
                    "animated_joints": len(anim_joints),
                    "moving_joint_channels": moving_j_chans,
                }
            )

    if any(k in mesh_info for k in EXPECTED_HEAD_PART_MORPH_TARGETS):
        if set(control_max_disp.keys()) != set(CANONICAL_HEAD_CONTROLS_18):
            missing_c = sorted(set(CANONICAL_HEAD_CONTROLS_18) - set(control_max_disp.keys()))
            raise ValueError(f"GLB {glb_path} missing canonical 18-channel morph controls: {missing_c}")
        weak_c = [c for c in CANONICAL_HEAD_CONTROLS_18 if control_max_disp.get(c, 0.0) < 1.0e-3]
        if weak_c:
            raise ValueError(f"GLB {glb_path} canonical morph controls below 1mm displacement threshold: {weak_c}")

    if not world_pts_all:
        raise ValueError(f"No mesh vertices found in {glb_path}")
    merged = np.vstack(world_pts_all)
    if not np.all(np.isfinite(merged)):
        raise ValueError(f"Non-finite vertex coordinates in {glb_path}")

    return {
        "doc": doc,
        "bin_blob": bin_blob,
        "buf0_len": buf0_len,
        "aabb_m": (merged.min(axis=0), merged.max(axis=0)),
        "mesh_bases": all_mesh_names,
        "referenced_mesh_names": referenced_mesh_names,
        "mesh_info": mesh_info,
        "joint_names": joint_names,
        "joint_pb": joint_pb,
        "joint_parent": joint_parent,
        "joint_ancestors": joint_ancestors,
        "image_shas": image_shas,
        "control_max_disp": control_max_disp,
        "morph_target_map": morph_target_map,
        "animations": anim_summaries,
        "has_hair_nodes_or_bones": bool(has_hair_nodes_or_bones),
        "has_hair_material_or_image": bool(has_hair_material_or_image),
    }


def extract_glb_world_aabb_m(glb_path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Evaluates effective glTF 2.0 skinned/morphed/indexed vertices into canonical Blender Z-up world meters."""
    return evaluate_validated_glb_scene(glb_path)["aabb_m"]


def _validate_canonical_normalization(
    doc: dict[str, Any],
    label: str,
    *,
    geometry_aabb_m: tuple[np.ndarray, np.ndarray] | None = None,
    min_half_extent_m: float = 0.15,
    atol_m: float = 5.0e-4,
) -> tuple[np.ndarray, np.ndarray]:
    frame = doc.get("canonical_frame")
    if not isinstance(frame, dict):
        raise ValueError(f"{label} is missing canonical_frame metadata")
    if frame.get("delivery_space") != "world_meters":
        raise ValueError(f"{label} canonical_frame.delivery_space must be 'world_meters'")
    if frame.get("unit_cube_bounds") != [-1.0, 1.0]:
        raise ValueError(f"{label} canonical_frame.unit_cube_bounds must be [-1.0, 1.0]")
    norm = frame.get("normalization")
    if not isinstance(norm, dict):
        raise ValueError(f"{label} canonical_frame is missing reversible normalization transform")
    center = np.asarray(norm.get("center_m"), dtype=np.float64)
    lo = np.asarray(norm.get("aabb_min_m"), dtype=np.float64)
    hi = np.asarray(norm.get("aabb_max_m"), dtype=np.float64)
    half_ext = norm.get("half_extent_m")
    if (
        center.shape != (3,)
        or lo.shape != (3,)
        or hi.shape != (3,)
        or not (np.all(np.isfinite(center)) and np.all(np.isfinite(lo)) and np.all(np.isfinite(hi)))
        or not isinstance(half_ext, (int, float))
        or isinstance(half_ext, bool)
        or not np.isfinite(float(half_ext))
        or float(half_ext) <= 0.0
    ):
        raise ValueError(f"{label} canonical_frame.normalization has invalid numeric fields")
    if not np.all(hi > lo + 1.0e-3):
        raise ValueError(
            f"{label} canonical_frame.normalization requires strictly ordered nondegenerate bounds "
            f"(aabb_max_m > aabb_min_m + 1mm), got min={lo.tolist()} max={hi.tolist()}"
        )
    expected_center = 0.5 * (lo + hi)
    if not np.allclose(center, expected_center, atol=2.0e-5, rtol=0.0):
        raise ValueError(
            f"{label} canonical_frame.normalization center_m={center.tolist()} disagrees with AABB midpoint "
            f"{expected_center.tolist()}"
        )
    expected_half = 0.5 * float(np.max(hi - lo))
    if abs(float(half_ext) - expected_half) > 2.0e-5:
        raise ValueError(
            f"{label} canonical_frame.normalization half_extent_m={float(half_ext)} disagrees with AABB half-extent "
            f"{expected_half:.6f}"
        )
    if float(half_ext) < float(min_half_extent_m):
        raise ValueError(
            f"{label} canonical_frame.normalization half_extent_m={float(half_ext)} is below minimum "
            f"{min_half_extent_m}m for a full humanoid deliverable"
        )
    for pt in (lo, hi):
        canon = (pt - center) / float(half_ext)
        if float(np.max(np.abs(canon))) > 1.0005:
            raise ValueError(f"{label} canonical_frame.normalization does not map AABB into [-1, 1]^3")
    if geometry_aabb_m is not None:
        g_lo = np.asarray(geometry_aabb_m[0], dtype=np.float64).reshape(3)
        g_hi = np.asarray(geometry_aabb_m[1], dtype=np.float64).reshape(3)
        if not (np.allclose(lo, g_lo, atol=atol_m, rtol=0.0) and np.allclose(hi, g_hi, atol=atol_m, rtol=0.0)):
            diff_mm = max(float(np.max(np.abs(lo - g_lo))), float(np.max(np.abs(hi - g_hi)))) * 1000.0
            raise ValueError(
                f"{label} canonical_frame.normalization AABB disagrees with delivered geometry by {diff_mm:.3f}mm "
                f"(tol={atol_m * 1000.0:.3f}mm)"
            )
    return lo, hi


def _inspect_head_glb_inventory(glb_path: Path, head_dir: Path | None = None) -> dict[str, Any]:
    """Audits TotalHead GLB using unified glTF 2.0 evaluator plus head-specific materials, per-component anatomy, and joint provenance."""

    def _fail_result() -> dict[str, Any]:
        return {
            "bijection_valid": False,
            "primitives_valid": False,
            "anatomy_valid": False,
            "mesh_count": 0,
            "all_mesh_names": [],
            "referenced_mesh_names": [],
            "part_triangles": {},
            "part_boundary_edges": {},
            "has_hair_nodes_or_bones": False,
            "has_hair_material_or_image": False,
        }

    try:
        ev = evaluate_validated_glb_scene(glb_path)
    except Exception:
        return _fail_result()

    doc = ev["doc"]
    all_mesh_names: list[str] = ev["mesh_bases"]
    referenced_mesh_names: list[str] = ev["referenced_mesh_names"]
    mesh_info: dict[str, dict[str, Any]] = ev["mesh_info"]
    joint_names: list[str] = ev["joint_names"]
    joint_pb: dict[str, np.ndarray] = ev["joint_pb"]
    joint_parent: dict[str, str | None] = ev["joint_parent"]
    joint_ancestors: dict[str, set[str]] = ev["joint_ancestors"]
    mesh_count = len(all_mesh_names)

    # Head-specific 1:1 material/image/disk PNG parity.
    primitives_valid = True
    if len(doc.get("materials", [])) != mesh_count or len(doc.get("images", [])) != mesh_count:
        primitives_valid = False

    used_mat_indices: set[int] = set()
    used_img_indices: set[int] = set()
    part_triangles: dict[str, int] = {}
    part_boundary_edges: dict[str, int] = {}

    for m_base in all_mesh_names:
        mi = mesh_info[m_base]
        part_triangles[m_base] = int(mi["tris"])
        part_boundary_edges[m_base] = int(mi["b_edges"])
        expected_mat_bases = {m_base, f"{m_base}_NPR", f"MAT_{m_base}", f"MAT_Head_{m_base}"}
        disk_png_sha: str | None = None
        if head_dir is not None:
            png_p = Path(head_dir) / f"{m_base}.png"
            if png_p.is_file() and png_p.stat().st_size > 0:
                disk_png_sha = _sha256_file(png_p)
            else:
                primitives_valid = False
        for pm in mi["prim_materials"]:
            mat_i = int(pm["mat_idx"])
            img_i = int(pm["base_color_img_idx"])
            mat_base = str(pm["mat_name"]).strip().split(".")[0]
            img_base = str(pm["base_color_img_name"]).strip().split(".")[0]
            if mat_base not in expected_mat_bases or img_base != m_base:
                primitives_valid = False
            if mat_i in used_mat_indices or img_i in used_img_indices:
                primitives_valid = False
            used_mat_indices.add(mat_i)
            used_img_indices.add(img_i)
            if disk_png_sha is not None and pm["base_color_img_sha256"] != disk_png_sha:
                primitives_valid = False

    if len(used_mat_indices) != mesh_count or len(used_img_indices) != mesh_count:
        primitives_valid = False

    # Intrinsic per-component 3D anatomy, Hair-Skin spatial association, and anatomical joint rest-position/hierarchy provenance.
    anatomy_valid = True
    req_core = ("Skin", "Eye_L", "Eye_R", "Eyebrow_Eyelash", "Oral")
    allowed_head_parts = set(req_core) | {"Hair"}
    if not all(k in mesh_info for k in req_core) or not set(all_mesh_names).issubset(allowed_head_parts):
        anatomy_valid = False
    else:
        sk = mesh_info["Skin"]
        el = mesh_info["Eye_L"]
        er = mesh_info["Eye_R"]
        eb = mesh_info["Eyebrow_Eyelash"]
        or_s = mesh_info["Oral"]
        sk_lo, sk_hi, sk_c = sk["lo"], sk["hi"], sk["center"]
        sk_span = sk_hi - sk_lo

        if (
            sk["comps"] != 1
            or sk["b_edges"] < 48
            or float(sk_span[2]) < 0.08
            or sk["chi"] != -2
            or len(sk["boundary_loops"]) != 4
        ):
            anatomy_valid = False
        if (
            el["comps"] != 1
            or el["b_edges"] != 0
            or float(el["center"][0]) <= 0.003
            or float(np.max(el["hi"] - el["lo"])) > 0.08
            or np.any(el["lo"] < sk_lo - 0.02)
            or np.any(el["hi"] > sk_hi + 0.02)
        ):
            anatomy_valid = False
        if (
            er["comps"] != 1
            or er["b_edges"] != 0
            or float(er["center"][0]) >= -0.003
            or float(np.max(er["hi"] - er["lo"])) > 0.08
            or np.any(er["lo"] < sk_lo - 0.02)
            or np.any(er["hi"] > sk_hi + 0.02)
        ):
            anatomy_valid = False

        eye_min_lo_z = min(float(el["lo"][2]), float(er["lo"][2]))
        eye_max_hi_z = max(float(el["hi"][2]), float(er["hi"][2]))
        eye_min_cz = min(float(el["center"][2]), float(er["center"][2]))

        # Upper-cranium single-shell outward-normal check rejects Hair tubes bridged onto Skin.
        sk_pb = sk["all_pb"]
        sk_t = sk["all_t"]
        t0, t1, t2 = sk_pb[sk_t[:, 0]], sk_pb[sk_t[:, 1]], sk_pb[sk_t[:, 2]]
        tc = (t0 + t1 + t2) / 3.0
        upper_mask = tc[:, 2] > eye_max_hi_z + 0.015
        if int(upper_mask.sum()) < 100:
            anatomy_valid = False
        else:
            tn = np.cross(t1[upper_mask] - t0[upper_mask], t2[upper_mask] - t0[upper_mask])
            tn /= np.maximum(np.linalg.norm(tn, axis=1, keepdims=True), 1.0e-12)
            cranial_origin = np.array([[float(sk_c[0]), float(sk_c[1]), eye_min_cz]], dtype=np.float64)
            rd = tc[upper_mask] - cranial_origin
            rd /= np.maximum(np.linalg.norm(rd, axis=1, keepdims=True), 1.0e-12)
            if float(np.min(np.sum(tn * rd, axis=1))) < 0.35:
                anatomy_valid = False

        # Every Eyebrow_Eyelash connected component must individually be an open periocular anterior sheet (blocks concealed closed Hair).
        eb_comps = eb["components"]
        if not (1 <= len(eb_comps) <= 16):
            anatomy_valid = False
        else:
            for c in eb_comps:
                c_lo, c_hi = c["lo"], c["hi"]
                if (
                    c["b_edges"] < 8
                    or float(c_hi[1]) > float(sk_c[1])
                    or float(c_lo[2]) < eye_min_lo_z - 0.025
                    or float(c_hi[2]) > eye_max_hi_z + 0.035
                    or float(c_lo[0]) < float(er["lo"][0]) - 0.025
                    or float(c_hi[0]) > float(el["hi"][0]) + 0.025
                    or float(np.max(c_hi - c_lo)) > 0.09
                ):
                    anatomy_valid = False
                    break

        # Every Oral connected component must individually be an open sheet inside the lower anterior oral cavity.
        or_comps = or_s["components"]
        if not (1 <= len(or_comps) <= 12):
            anatomy_valid = False
        else:
            for c in or_comps:
                c_lo, c_hi = c["lo"], c["hi"]
                if (
                    c["b_edges"] < 8
                    or np.any(c_lo < sk_lo - 0.003)
                    or np.any(c_hi > sk_hi + 0.003)
                    or float(c_hi[2]) >= eye_min_cz
                    or float(c_hi[1]) >= float(sk_c[1]) + 0.02
                    or float(c_lo[0]) < -0.055
                    or float(c_hi[0]) > 0.055
                ):
                    anatomy_valid = False
                    break

        # Anatomical joint inventory, hierarchy, and 3D rest-position association.
        core_joints = {"neck", "head", "eye.L", "eye.R"}
        jset = set(joint_names)
        if not core_joints.issubset(jset):
            anatomy_valid = False
        else:
            extra_joints = jset - core_joints
            if "Hair" not in mesh_info:
                if extra_joints:
                    anatomy_valid = False
            else:
                if not all(jn.startswith("HairGen_") and "head" in joint_ancestors.get(jn, set()) for jn in extra_joints):
                    anatomy_valid = False
            if (
                joint_parent.get("head") != "neck"
                or joint_parent.get("eye.L") != "head"
                or joint_parent.get("eye.R") != "head"
            ):
                anatomy_valid = False
            jp_el = joint_pb["eye.L"]
            jp_er = joint_pb["eye.R"]
            jp_head = joint_pb["head"]
            jp_neck = joint_pb["neck"]
            if (
                float(jp_el[0]) <= 0.005
                or float(np.linalg.norm(jp_el - el["center"])) > 0.012
                or float(jp_er[0]) >= -0.005
                or float(np.linalg.norm(jp_er - er["center"])) > 0.012
                or float(jp_head[2]) <= float(jp_neck[2]) + 0.005
                or np.any(jp_head < sk_lo - 0.03)
                or np.any(jp_head > sk_hi + 0.03)
            ):
                anatomy_valid = False

        # Per-part active skin-joint provenance (evaluated strictly over referenced vertices).
        if el["active_joints"] != {"eye.L"}:
            anatomy_valid = False
        if er["active_joints"] != {"eye.R"}:
            anatomy_valid = False
        if eb["active_joints"] != {"head"}:
            anatomy_valid = False
        if or_s["active_joints"] != {"head"}:
            anatomy_valid = False
        if sk["active_joints"] != {"neck", "head"}:
            anatomy_valid = False

        if "Hair" in mesh_info:
            hr = mesh_info["Hair"]
            hr_lo, hr_hi, hr_c = hr["lo"], hr["hi"], hr["center"]
            hr_span = hr_hi - hr_lo
            allowed_hair_joints = {"head"} | {jn for jn in joint_names if jn.startswith("HairGen_")}
            hair_j = hr["active_joints"]
            if (
                hr["b_edges"] != 0
                or any(c["b_edges"] != 0 for c in hr["components"])
                or float(hr_hi[2]) <= eye_max_hi_z
                or float(hr_span[0]) < 0.80 * float(sk_span[0])
                or float(hr_span[1]) < 0.80 * float(sk_span[1])
                or float(hr_span[0]) > 3.5 * float(sk_span[0])
                or float(hr_span[1]) > 3.5 * float(sk_span[1])
                or float(hr_span[2]) > 6.0 * float(sk_span[2])
                or abs(float(hr_c[0] - sk_c[0])) > 0.12
                or abs(float(hr_c[1] - sk_c[1])) > 0.18
                or float(hr_lo[2]) > float(sk_hi[2]) - 0.03
                or float(hr_lo[2]) < float(sk_lo[2]) - 1.20
                or float(hr_hi[2]) > float(sk_hi[2]) + 0.35
                or not hair_j
                or not hair_j.issubset(allowed_hair_joints)
            ):
                anatomy_valid = False
            else:
                sk_u = sk["uniq_pts"]
                hr_u = hr["uniq_pts"]
                global_min_d = float(np.sqrt(((hr_u[:, None, :] - sk_u[None, :, :]) ** 2).sum(axis=2)).min())
                if global_min_d > 0.020:
                    anatomy_valid = False
                else:
                    for c in hr["components"]:
                        c_pts_h = c["pts"]
                        c_min_d = float(np.sqrt(((c_pts_h[:, None, :] - sk_u[None, :, :]) ** 2).sum(axis=2)).min())
                        if (
                            c_min_d > 0.045
                            or np.any(c["lo"] > sk_hi + np.array([0.30, 0.30, 0.35], dtype=np.float64))
                            or np.any(c["hi"] < sk_lo - np.array([0.30, 0.30, 1.20], dtype=np.float64))
                        ):
                            anatomy_valid = False
                            break

    bijection_valid = bool(primitives_valid and anatomy_valid and len(referenced_mesh_names) == mesh_count)
    return {
        "bijection_valid": bijection_valid,
        "primitives_valid": bool(primitives_valid),
        "anatomy_valid": bool(anatomy_valid),
        "mesh_count": mesh_count,
        "all_mesh_names": all_mesh_names,
        "referenced_mesh_names": referenced_mesh_names,
        "part_triangles": part_triangles,
        "part_boundary_edges": part_boundary_edges,
        "has_hair_nodes_or_bones": bool(ev["has_hair_nodes_or_bones"]),
        "has_hair_material_or_image": bool(ev["has_hair_material_or_image"]),
        "_ev": ev,
    }

def extract_and_validate_head_licenses(
    head_dir: Path,
    explicit_license: str | None = None,
    *,
    strict_production_license: bool = False,
) -> dict[str, Any]:
    """Fail-closed validation separating explicit head source provenance from hair/component licenses."""
    head_dir = Path(head_dir)
    asset_path = head_dir / "asset.json"
    if not asset_path.is_file():
        raise FileNotFoundError(f"Missing head asset manifest: {asset_path}")
    asset = json.loads(asset_path.read_text(encoding="utf-8"))
    report_path = head_dir / "report.json"
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.is_file() else {}
    bindings_path = head_dir / "bindings.json"
    bindings = json.loads(bindings_path.read_text(encoding="utf-8")) if bindings_path.is_file() else {}

    def _collect(vals: list[Any]) -> list[str]:
        out: list[str] = []
        for val in vals:
            if isinstance(val, str) and val.strip():
                s = val.strip()
                if s not in out:
                    out.append(s)
            elif isinstance(val, (list, tuple)):
                for item in val:
                    if isinstance(item, str) and item.strip():
                        s = item.strip()
                        if s not in out:
                            out.append(s)
        return out

    # Explicit head source provenance ONLY — generic top-level `licenses` arrays or `hair.licenses` cannot authorize a head.
    head_source_licenses = _collect(
        [
            asset.get("source_license"),
            asset.get("head_source_license"),
            report.get("source_license"),
            report.get("head_source_license"),
            explicit_license,
        ]
    )
    if not head_source_licenses:
        raise ValueError(
            f"Missing explicit head source license provenance for {head_dir}; "
            "hair component licenses or generic licenses arrays alone cannot authorize an unlabeled head — "
            "declare source_license in head manifests or pass head_license explicitly"
        )
    src_scope = "production_core" if strict_production_license else "asset_source"
    for lic in head_source_licenses:
        validate_license_gate(lic, scope=src_scope)

    asset_hm = asset.get("hair_mode")
    report_hm = report.get("hair_mode")
    if asset_hm is not None and report_hm is not None and asset_hm != report_hm:
        raise ValueError(f"Head report hair_mode={report_hm!r} conflicts with asset hair_mode={asset_hm!r}")
    hair_mode = str(asset_hm if asset_hm is not None else (report_hm if report_hm is not None else "auto_hairdeck"))
    if hair_mode not in ("auto_hairdeck", "external_glb", "none"):
        raise ValueError(f"Unsupported head hair_mode={hair_mode!r} in {head_dir}")

    hair_sec = report.get("hair") if isinstance(report.get("hair"), dict) else {}
    hair_licenses = _collect(
        [
            hair_sec.get("licenses"),
            hair_sec.get("license"),
            asset.get("hair_license"),
        ]
    )
    comp_scope = "production_core" if strict_production_license else "any"
    # Always validate EVERY declared component license regardless of hair_mode.
    for lic in hair_licenses:
        validate_license_gate(lic, scope=comp_scope)

    glb_path = head_dir / "head.glb"
    blend_path = head_dir / "head.blend"
    requires_glb = (hair_mode == "none") or ("parts" in asset) or ("sha256" in asset)
    glb_inv: dict[str, Any] | None = None
    if requires_glb and not glb_path.is_file():
        raise FileNotFoundError(f"Missing required head.glb for head license validation in {head_dir}")
    if requires_glb and not blend_path.is_file():
        raise FileNotFoundError(f"Missing required head.blend for head license validation in {head_dir}")
    if glb_path.is_file():
        sha_map = asset.get("sha256")
        if isinstance(sha_map, dict) and "head.glb" in sha_map:
            if _sha256_file(glb_path) != str(sha_map["head.glb"]):
                raise ValueError(f"Head asset head.glb SHA-256 mismatch against asset.json in {head_dir}")
        glb_inv = _inspect_head_glb_inventory(glb_path, head_dir=head_dir)
        if not (glb_inv["bijection_valid"] and glb_inv["primitives_valid"] and glb_inv["anatomy_valid"]):
            raise ValueError(
                f"Head GLB in {head_dir} failed strict inventory/primitive/anatomy validation "
                f"(bijection={glb_inv['bijection_valid']}, primitives={glb_inv['primitives_valid']}, "
                f"anatomy={glb_inv['anatomy_valid']})"
            )
        if blend_path.is_file():
            if isinstance(sha_map, dict) and "head.blend" in sha_map:
                if _sha256_file(blend_path) != str(sha_map["head.blend"]):
                    raise ValueError(f"Head asset head.blend SHA-256 mismatch against asset.json in {head_dir}")
            _verify_blend_glb_parity(blend_path, glb_inv["_ev"], vid_attr="_TH_VID")
        raw_socks = asset.get("sockets")
        if isinstance(raw_socks, dict) and (
            "neck" in raw_socks or any(str(k).startswith("neck_") for k in raw_socks)
        ):
            _verify_head_neck_socket_geometry(asset, glb_inv["_ev"], head_dir)

    if hair_mode == "none":
        parts_list = asset.get("parts") if isinstance(asset.get("parts"), list) else []
        bind_tex = bindings.get("textures") if isinstance(bindings.get("textures"), dict) else {}
        glb_has_hair_or_anomaly = False
        if glb_inv is not None:
            tot_q = asset.get("total_quads")
            tri_mismatch = (
                isinstance(tot_q, int)
                and not isinstance(tot_q, bool)
                and tot_q > 0
                and sum(glb_inv["part_triangles"].values()) != 2 * tot_q
            )
            glb_has_hair_or_anomaly = (
                ("Hair" in glb_inv["all_mesh_names"])
                or ("Hair" in glb_inv["referenced_mesh_names"])
                or glb_inv["has_hair_nodes_or_bones"]
                or glb_inv["has_hair_material_or_image"]
                or (glb_inv["mesh_count"] != 5)
                or tri_mismatch
            )
        bind_bones = bindings.get("bones") if isinstance(bindings.get("bones"), list) else []
        has_hair_bones = any(str(b).startswith("HairGen") for b in bind_bones)
        has_contradiction = (
            bool(hair_licenses)
            or (report.get("hair") is not None)
            or ("Hair" in parts_list)
            or (asset.get("hair_triangles") not in (None, 0))
            or (report.get("hair_triangles") not in (None, 0))
            or (head_dir / "Hair.png").exists()
            or ("Hair.png" in bind_tex)
            or has_hair_bones
            or glb_has_hair_or_anomaly
        )
        if has_contradiction:
            raise ValueError(
                f"Contradictory hair_mode='none' on head bundle {head_dir} carrying Hair geometry, textures, "
                "or component provenance"
            )
    else:
        if not hair_licenses:
            raise ValueError(f"Head with hair_mode={hair_mode!r} in {head_dir} is missing hair license provenance")
        if glb_inv is not None and ("Hair" not in glb_inv["all_mesh_names"] or glb_inv["mesh_count"] != 6):
            raise ValueError(
                f"Head GLB in {head_dir} is missing valid Hair part for hair_mode={hair_mode!r}"
            )

    all_licenses: list[str] = []
    for lic in [*head_source_licenses, *hair_licenses]:
        if lic not in all_licenses:
            all_licenses.append(lic)
    return {
        "head_license": head_source_licenses[0],
        "head_source_licenses": head_source_licenses,
        "hair_licenses": hair_licenses,
        "all_licenses": all_licenses,
    }


def _verify_head_neck_socket_geometry(asset: dict[str, Any], ev: dict[str, Any], hdir: Path) -> None:
    """Enforces 0.1 mm Euclidean parity and 100% neck-joint pinning on TotalHead Skin socket vertices."""
    _, sock, neck_world, _ = resolve_neck_socket_from_manifest(asset)
    ring_ids = sock.get("skin_vertex_indices") if "skin_vertex_indices" in sock else sock.get("vertex_indices")
    if (
        not isinstance(ring_ids, list)
        or len(ring_ids) != len(neck_world)
        or not all(isinstance(v, int) and not isinstance(v, bool) for v in ring_ids)
        or len(set(ring_ids)) != len(ring_ids)
    ):
        raise ValueError(f"Head neck socket in {hdir} has missing or malformed skin_vertex_indices")
    sk_info = ev["mesh_info"]["Skin"]
    sk_pb = sk_info.get("pb_by_vid")
    sk_nw = sk_info.get("neck_min_w_by_vid")
    sk_all_vids = sk_info.get("all_vids")
    sk_all_pb = sk_info.get("all_pb")
    if sk_pb is None or sk_nw is None or sk_all_vids is None:
        raise ValueError(f"Head head.glb in {hdir} missing _TH_VID Skin vertex or neck-weight map")
    for k_r, vid_r in enumerate(ring_ids):
        if not (0 <= vid_r < len(sk_pb)):
            raise ValueError(f"Head neck socket vertex index {vid_r} out of range in {hdir}")
        if float(sk_nw[vid_r]) < 1.0 - 1.0e-5:
            raise ValueError(
                f"Head neck ring vertex {vid_r} in {hdir} is not pinned 100% to 'neck' joint (w={sk_nw[vid_r]:.6f})"
            )
        rec_pts = sk_all_pb[sk_all_vids == vid_r]
        err_m = max(
            float(np.linalg.norm(sk_pb[vid_r] - neck_world[k_r])),
            float(np.linalg.norm(rec_pts - neck_world[k_r][None, :], axis=1).max()) if len(rec_pts) else 1.0,
        )
        if err_m > 1.0e-4:
            raise ValueError(
                f"Head neck ring vertex {vid_r} in {hdir} disagrees with manifest coordinates by {err_m * 1000.0:.4f}mm (> 0.1mm)"
            )


def _verify_engine_status_evidence(
    bundle_dir: Path,
    asset: dict[str, Any],
    bindings: dict[str, Any],
    report: dict[str, Any],
    *,
    glb_sha256: str,
) -> None:
    """Enforces cross-manifest engine_status consistency and binds verified status to current GLB digest."""
    statuses: list[str] = []
    for label, doc in (("asset.json", asset), ("bindings.json", bindings), ("report.json", report)):
        if isinstance(doc, dict) and "engine_status" in doc:
            st = doc["engine_status"]
            if st not in ("pending", "verified"):
                raise ValueError(f"{label} in {bundle_dir} has invalid engine_status={st!r}")
            statuses.append(st)
    if len(set(statuses)) > 1:
        raise ValueError(f"Conflicting engine_status values across manifests in {bundle_dir}: {statuses}")
    is_verified = ("verified" in statuses) or any(
        isinstance(doc, dict) and doc.get("verified_engine") is not None for doc in (asset, bindings, report)
    )
    if not is_verified:
        return
    ue_path = bundle_dir / "ue59_report.json"
    if not ue_path.is_file():
        raise ValueError(f"Bundle {bundle_dir} claims verified engine status without ue59_report.json")
    try:
        ue_doc = json.loads(ue_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError(f"Unreadable ue59_report.json in {bundle_dir}: {exc}") from exc
    if not isinstance(ue_doc, dict) or ue_doc.get("passed") is not True:
        raise ValueError(f"ue59_report.json in {bundle_dir} did not pass")
    if str(ue_doc.get("rhi_name", "")).upper() != "D3D12":
        raise ValueError(f"ue59_report.json in {bundle_dir} lacks D3D12 rhi_name")
    if not str(ue_doc.get("engine_version", "")).startswith("5.9."):
        raise ValueError(f"ue59_report.json in {bundle_dir} engine_version is not 5.9.x")
    ue_gates = ue_doc.get("gates")
    if not isinstance(ue_gates, dict) or len(ue_gates) < 8 or not all(v is True for v in ue_gates.values()):
        raise ValueError(f"ue59_report.json in {bundle_dir} has incomplete or failed gates")
    if str(ue_doc.get("glb_sha256", "")) != glb_sha256:
        raise ValueError(
            f"ue59_report.json in {bundle_dir} glb_sha256={ue_doc.get('glb_sha256')!r} disagrees with delivered GLB {glb_sha256!r}"
        )
    rhi_ev_name = ue_doc.get("rhi_evidence_file")
    if isinstance(rhi_ev_name, str) and rhi_ev_name.strip():
        rhi_ev_path = bundle_dir / rhi_ev_name
        if not rhi_ev_path.is_file() or rhi_ev_path.stat().st_size == 0:
            raise ValueError(f"ue59_report.json in {bundle_dir} references missing RHI evidence file {rhi_ev_name!r}")


def validate_verified_body_bundle(
    body_dir: Path,
    *,
    strict_production_license: bool = False,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Fail-closed validation of a TotalBody deliverable directory before assembly."""
    bdir = Path(body_dir).resolve()
    for req_file in ("asset.json", "bindings.json", "report.json", "body.blend", "body.glb"):
        if not (bdir / req_file).is_file():
            raise FileNotFoundError(f"Missing required TotalBody deliverable file: {bdir / req_file}")
    asset = json.loads((bdir / "asset.json").read_text(encoding="utf-8"))
    bindings = json.loads((bdir / "bindings.json").read_text(encoding="utf-8"))
    report = json.loads((bdir / "report.json").read_text(encoding="utf-8"))

    if bindings.get("schema") != SCHEMA_BODY_BINDINGS:
        raise ValueError(
            f"Unsupported TotalBody bindings schema {bindings.get('schema')!r} in {bdir} "
            f"(expected {SCHEMA_BODY_BINDINGS!r})"
        )
    if report.get("schema") != SCHEMA_BODY_REPORT:
        raise ValueError(
            f"Unsupported TotalBody report schema {report.get('schema')!r} in {bdir} "
            f"(expected {SCHEMA_BODY_REPORT!r})"
        )
    if report.get("passed") is not True:
        raise ValueError(f"TotalBody report in {bdir} did not pass (passed={report.get('passed')!r})")
    gates = report.get("gates")
    if not isinstance(gates, dict) or not REQUIRED_BODY_GATES.issubset(gates.keys()):
        missing = sorted(REQUIRED_BODY_GATES - set(gates.keys())) if isinstance(gates, dict) else sorted(REQUIRED_BODY_GATES)
        raise ValueError(f"TotalBody report in {bdir} is missing required gates: {missing}")
    if not all(v is True for v in gates.values()):
        raise ValueError(f"TotalBody report in {bdir} has failed gates")

    material_track = asset.get("material_track")
    if material_track not in MATERIAL_TRACKS:
        raise ValueError(f"TotalBody asset in {bdir} has invalid material_track={material_track!r}")
    if bindings.get("material_track") != material_track:
        raise ValueError(
            f"TotalBody bindings material_track={bindings.get('material_track')!r} conflicts with asset {material_track!r}"
        )
    asset_tex = asset.get("textures")
    bind_tex = bindings.get("textures")
    if not isinstance(asset_tex, dict) or not isinstance(bind_tex, dict):
        raise ValueError(f"TotalBody asset/bindings in {bdir} must declare texture inventories")
    req_tex = set(REQUIRED_BODY_TEXTURES_BY_TRACK[str(material_track)])
    if not req_tex.issubset(bind_tex.keys()) or not req_tex.issubset(asset_tex.keys()):
        raise ValueError(
            f"TotalBody {material_track!r} bundle in {bdir} is missing required texture declarations: "
            f"required={sorted(req_tex)}, asset={sorted(asset_tex.keys())}, bindings={sorted(bind_tex.keys())}"
        )
    for fname in sorted(req_tex | set(asset_tex.keys()) | set(bind_tex.keys())):
        fpath = bdir / str(fname)
        if not fpath.is_file() or fpath.stat().st_size == 0:
            raise FileNotFoundError(f"Missing or empty required TotalBody texture: {fpath}")

    actual_glb_sha = _sha256_file(bdir / "body.glb")
    if actual_glb_sha != str(asset.get("glb_sha256", "")):
        raise ValueError(f"TotalBody body.glb SHA-256 mismatch against asset.json in {bdir}")
    if _sha256_file(bdir / "body.blend") != str(asset.get("blend_sha256", "")):
        raise ValueError(f"TotalBody body.blend SHA-256 mismatch against asset.json in {bdir}")

    body_eval = evaluate_validated_glb_scene(bdir / "body.glb")
    if body_eval["mesh_bases"] != ["Body"]:
        raise ValueError(f"TotalBody body.glb in {bdir} must contain exactly ['Body'], got {body_eval['mesh_bases']!r}")
    _verify_blend_glb_parity(bdir / "body.blend", body_eval, vid_attr="_TB_VID")

    anims = body_eval.get("animations", [])
    if not any(
        a["max_samples"] >= 65
        and a["duration_s"] >= 1.0
        and a["animated_joints"] >= 10
        and a["moving_joint_channels"] >= 10
        for a in anims
    ):
        raise ValueError(f"TotalBody body.glb in {bdir} is missing a valid multi-joint 65-sample stress ROM animation")

    bc_sha = _sha256_file(bdir / "BaseColor.png")
    nrm_sha = _sha256_file(bdir / "Normal.png")
    if bc_sha == nrm_sha:
        raise ValueError(f"TotalBody BaseColor.png and Normal.png in {bdir} cannot be byte-identical")
    orm_sha = _sha256_file(bdir / "ORM.png") if material_track == "pbr_realistic" else None
    if orm_sha is not None and orm_sha in (bc_sha, nrm_sha):
        raise ValueError(f"TotalBody ORM.png in {bdir} duplicates BaseColor.png or Normal.png")

    b_info = body_eval["mesh_info"]["Body"]
    for pi, pm in enumerate(b_info["prim_materials"]):
        if str(pm["mat_name"]).split(".")[0] != "MAT_TotalBody":
            raise ValueError(f"TotalBody primitive[{pi}] material {pm['mat_name']!r} != 'MAT_TotalBody' in {bdir}")
        if pm["base_color_img_sha256"] != bc_sha:
            raise ValueError(f"TotalBody primitive[{pi}] baseColorTexture does not match BaseColor.png in {bdir}")
        if pm["normal_img_sha256"] != nrm_sha:
            raise ValueError(f"TotalBody primitive[{pi}] normalTexture does not match Normal.png in {bdir}")
        if material_track == "pbr_realistic":
            if (
                pm["mr_img_sha256"] != orm_sha
                or pm["occlusion_img_sha256"] != orm_sha
                or pm["has_emissive"]
                or pm["emissive_factor_max"] > 1.0e-6
                or not (0.5 <= pm["metallic_factor"] <= 1.0)
                or not (0.5 <= pm["roughness_factor"] <= 1.0)
            ):
                raise ValueError(
                    f"TotalBody pbr_realistic primitive[{pi}] in {bdir} violates ORM metallicRoughness/occlusion/emissive contract"
                )
        else:
            if (
                pm["mr_img_sha256"] is not None
                or pm["occlusion_img_sha256"] is not None
                or pm["metallic_factor"] > 0.1
                or pm["roughness_factor"] < 0.1
            ):
                raise ValueError(
                    f"TotalBody npr_anime primitive[{pi}] in {bdir} carries unexpected PBR ORM/occlusion or metallic/roughness override"
                )
            if pm["emissive_img_sha256"] is not None:
                if pm["emissive_img_sha256"] != bc_sha:
                    raise ValueError(
                        f"TotalBody npr_anime primitive[{pi}] emissiveTexture does not match BaseColor.png in {bdir}"
                    )
            elif pm["emissive_factor_max"] > 1.0e-6:
                raise ValueError(
                    f"TotalBody npr_anime primitive[{pi}] carries emissiveFactor without BaseColor emissiveTexture in {bdir}"
                )

    _, sock, neck_world, _ = resolve_neck_socket_from_manifest(asset)
    ring_ids = sock["vertex_indices"]
    b_pb_by_vid = b_info["pb_by_vid"]
    b_n01_w = b_info["neck01_min_w_by_vid"]
    b_all_vids = b_info.get("all_vids")
    b_all_pb = b_info.get("all_pb")
    if b_pb_by_vid is None or b_n01_w is None or b_all_vids is None:
        raise ValueError(f"TotalBody body.glb in {bdir} missing _TB_VID vertex map")
    for k_r, vid_r in enumerate(ring_ids):
        if not (0 <= int(vid_r) < len(b_pb_by_vid)):
            raise ValueError(f"TotalBody neck socket vertex index {vid_r} out of range in {bdir}")
        if float(b_n01_w[int(vid_r)]) < 1.0 - 1.0e-5:
            raise ValueError(
                f"TotalBody neck ring vertex {vid_r} in {bdir} is not pinned 100% to neck_01 (w={b_n01_w[int(vid_r)]:.6f})"
            )
        rec_pts = b_all_pb[b_all_vids == int(vid_r)]
        neck_err_m = max(
            float(np.linalg.norm(b_pb_by_vid[int(vid_r)] - neck_world[k_r])),
            float(np.linalg.norm(rec_pts - neck_world[k_r][None, :], axis=1).max()) if len(rec_pts) else 1.0,
        )
        if neck_err_m > 1.0e-4:
            raise ValueError(
                f"TotalBody neck ring vertex {vid_r} in {bdir} disagrees with manifest coordinates by {neck_err_m * 1000.0:.4f}mm (> 0.1mm)"
            )
    geom_aabb = body_eval["aabb_m"]
    validate_body_asset_manifest(
        asset,
        strict_production_license=strict_production_license,
        geometry_aabb_m=geom_aabb,
    )
    _verify_engine_status_evidence(bdir, asset, bindings, report, glb_sha256=actual_glb_sha)
    return asset, bindings, report


def validate_verified_head_bundle(
    head_dir: Path,
    explicit_head_license: str | None = None,
    *,
    strict_production_license: bool = False,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Fail-closed validation of a TotalHead deliverable directory before mating or assembly."""
    hdir = Path(head_dir).resolve()
    for req_file in ("asset.json", "bindings.json", "report.json", "head.blend", "head.glb"):
        if not (hdir / req_file).is_file():
            raise FileNotFoundError(f"Missing required TotalHead deliverable file: {hdir / req_file}")
    asset = json.loads((hdir / "asset.json").read_text(encoding="utf-8"))
    bindings = json.loads((hdir / "bindings.json").read_text(encoding="utf-8"))
    report = json.loads((hdir / "report.json").read_text(encoding="utf-8"))

    if asset.get("schema") != "total.head.asset_m7/1":
        raise ValueError(f"Unsupported head asset schema {asset.get('schema')!r} in {hdir}")
    if bindings.get("schema") != "total.head.bindings_m7/1":
        raise ValueError(f"Unsupported head bindings schema {bindings.get('schema')!r} in {hdir}")
    if report.get("schema") != "total.head.stage2_m7_report/1":
        raise ValueError(f"Unsupported head report schema {report.get('schema')!r} in {hdir}")
    if asset.get("zero_master_reuse") is not True:
        raise ValueError(f"Head asset in {hdir} must declare zero_master_reuse=True")
    if asset.get("roundtrip_passed") is not True:
        raise ValueError(f"Head asset in {hdir} must declare roundtrip_passed=True")
    if report.get("passed") is not True:
        raise ValueError(f"Head report in {hdir} did not pass (passed={report.get('passed')!r})")
    gates = report.get("gates")
    if not isinstance(gates, dict) or not REQUIRED_HEAD_M7_GATES.issubset(gates.keys()):
        missing = sorted(REQUIRED_HEAD_M7_GATES - set(gates.keys())) if isinstance(gates, dict) else sorted(REQUIRED_HEAD_M7_GATES)
        raise ValueError(f"Head report in {hdir} is missing required gates: {missing}")
    if not all(v is True for v in gates.values()):
        raise ValueError(f"Head report in {hdir} has failed gates")

    # Enforce canonical 18-channel facial contract and strict neck socket ownership.
    if list(asset.get("controls", ())) != list(CANONICAL_HEAD_CONTROLS_18):
        raise ValueError(f"Head asset controls in {hdir} do not match canonical 18-channel contract")
    if list(bindings.get("controls", ())) != list(CANONICAL_HEAD_CONTROLS_18):
        raise ValueError(f"Head bindings controls in {hdir} do not match canonical 18-channel contract")
    resolve_neck_socket_from_manifest(asset)

    hair_mode = asset.get("hair_mode")
    if hair_mode not in ("auto_hairdeck", "external_glb", "none"):
        raise ValueError(f"Unsupported head hair_mode={hair_mode!r} in {hdir}")
    if report.get("hair_mode") != hair_mode:
        raise ValueError(f"Head report hair_mode={report.get('hair_mode')!r} conflicts with asset {hair_mode!r}")

    # Cross-check hair_mode against declared parts, triangle counts, report payload, and actual head.glb meshes
    # BEFORE deriving mandatory texture and hash inventories.
    expected_parts = {"Skin", "Eye_L", "Eye_R", "Eyebrow_Eyelash", "Oral"} | ({"Hair"} if hair_mode != "none" else set())
    asset_parts = asset.get("parts")
    if not isinstance(asset_parts, list) or len(asset_parts) != len(expected_parts) or set(asset_parts) != expected_parts:
        raise ValueError(
            f"Head asset parts={asset_parts!r} in {hdir} conflict with hair_mode={hair_mode!r} "
            f"(expected {sorted(expected_parts)})"
        )
    glb_inv = _inspect_head_glb_inventory(hdir / "head.glb", head_dir=hdir)
    if (
        not glb_inv["bijection_valid"]
        or not glb_inv["primitives_valid"]
        or not glb_inv["anatomy_valid"]
        or glb_inv["mesh_count"] != len(expected_parts)
        or set(glb_inv["all_mesh_names"]) != expected_parts
        or set(glb_inv["referenced_mesh_names"]) != expected_parts
    ):
        raise ValueError(
            f"Head GLB mesh inventory in {hdir} failed strict 1:1 bijection, primitive & anatomy check for "
            f"hair_mode={hair_mode!r}: bijection_valid={glb_inv['bijection_valid']}, "
            f"primitives_valid={glb_inv['primitives_valid']}, anatomy_valid={glb_inv['anatomy_valid']}, "
            f"all_meshes={glb_inv['all_mesh_names']}, referenced_meshes={glb_inv['referenced_mesh_names']}, "
            f"expected={sorted(expected_parts)}"
        )
    _verify_blend_glb_parity(hdir / "head.blend", glb_inv["_ev"], vid_attr="_TH_VID")
    _verify_head_neck_socket_geometry(asset, glb_inv["_ev"], hdir)
    # Cross-check per-part counts & welded boundary edges against report['blend']['parts'] and report['glb']['parts'].
    for rep_stage in ("blend", "glb"):
        stage_doc = report.get(rep_stage)
        stage_parts = stage_doc.get("parts") if isinstance(stage_doc, dict) else None
        if not isinstance(stage_parts, dict) or set(stage_parts.keys()) != expected_parts:
            raise ValueError(f"Head report.{rep_stage}.parts in {hdir} disagrees with expected parts {sorted(expected_parts)}")
        for pname in expected_parts:
            pentry = stage_parts[pname]
            if not isinstance(pentry, dict):
                raise ValueError(f"Head report.{rep_stage}.parts.{pname} must be a dict")
            if _require_strict_int(pentry.get("nonmanifold"), f"{rep_stage}.{pname}.nonmanifold") != 0:
                raise ValueError(f"Head report.{rep_stage}.parts.{pname} reports nonmanifold edges")
            rep_b = _require_strict_int(pentry.get("boundary"), f"{rep_stage}.{pname}.boundary")
            if rep_b != glb_inv["part_boundary_edges"].get(pname):
                raise ValueError(
                    f"Head {pname} boundary edge count {glb_inv['part_boundary_edges'].get(pname)} disagrees with "
                    f"report.{rep_stage}.parts.{pname}.boundary={rep_b}"
                )
            if pname == "Hair":
                rep_ht = _require_strict_int(pentry.get("triangles"), f"{rep_stage}.Hair.triangles")
                if rep_ht != glb_inv["part_triangles"].get("Hair"):
                    raise ValueError(f"Head Hair triangles disagree with report.{rep_stage}.parts.Hair.triangles={rep_ht}")
            else:
                rep_q = _require_strict_int(pentry.get("quads"), f"{rep_stage}.{pname}.quads")
                if 2 * rep_q != glb_inv["part_triangles"].get(pname):
                    raise ValueError(
                        f"Head {pname} triangles {glb_inv['part_triangles'].get(pname)} != 2 * report.{rep_stage}.quads ({rep_q})"
                    )
    a_skin_q = _require_strict_int(asset.get("skin_quads"), "asset.skin_quads")
    r_skin_q = _require_strict_int(report.get("skin_quads"), "report.skin_quads")
    a_tot_q = _require_strict_int(asset.get("total_quads"), "asset.total_quads")
    r_tot_q = _require_strict_int(report.get("total_quads"), "report.total_quads")
    if a_skin_q != r_skin_q or a_skin_q <= 0 or glb_inv["part_triangles"].get("Skin") != 2 * a_skin_q:
        raise ValueError(
            f"Head Skin triangle count {glb_inv['part_triangles'].get('Skin')} disagrees with declared skin_quads "
            f"(asset={a_skin_q}, report={r_skin_q})"
        )
    core_tri_sum = sum(glb_inv["part_triangles"].get(p, 0) for p in ("Skin", "Eye_L", "Eye_R", "Eyebrow_Eyelash", "Oral"))
    if a_tot_q != r_tot_q or a_tot_q <= 0 or core_tri_sum != 2 * a_tot_q:
        raise ValueError(
            f"Head core triangle sum {core_tri_sum} disagrees with declared total_quads "
            f"(asset={a_tot_q}, report={r_tot_q})"
        )
    a_hair_tris = _require_strict_int(asset.get("hair_triangles"), "asset.hair_triangles")
    r_hair_tris = _require_strict_int(report.get("hair_triangles"), "report.hair_triangles")
    if a_hair_tris != r_hair_tris or (a_hair_tris != 0 if hair_mode == "none" else a_hair_tris <= 0):
        raise ValueError(
            f"Head hair_triangles (asset={a_hair_tris}, report={r_hair_tris}) conflict with hair_mode={hair_mode!r}"
        )
    if hair_mode == "none":
        bind_bones = bindings.get("bones") if isinstance(bindings.get("bones"), list) else []
        if (
            glb_inv["has_hair_nodes_or_bones"]
            or glb_inv["has_hair_material_or_image"]
            or any(str(b).startswith("HairGen") for b in bind_bones)
        ):
            raise ValueError(f"Head bundle {hdir} retains Hair nodes/bones/materials/images despite hair_mode='none'")
        if report.get("hair") is not None:
            raise ValueError(f"Head report in {hdir} carries non-null 'hair' payload despite hair_mode='none'")
        if (hdir / "Hair.png").exists():
            raise ValueError(f"Head bundle {hdir} carries Hair.png on disk despite hair_mode='none'")
    else:
        if glb_inv["part_triangles"].get("Hair") != a_hair_tris:
            raise ValueError(
                f"Head Hair triangle count {glb_inv['part_triangles'].get('Hair')} disagrees with declared "
                f"hair_triangles={a_hair_tris}"
            )
        if not isinstance(report.get("hair"), dict) or not report["hair"]:
            raise ValueError(f"Head report in {hdir} missing non-empty 'hair' payload for hair_mode={hair_mode!r}")

    req_head_textures = set(REQUIRED_HEAD_TEXTURES_CORE) | ({"Hair.png"} if hair_mode != "none" else set())
    bind_tex = bindings.get("textures")
    if not isinstance(bind_tex, dict) or not req_head_textures.issubset(bind_tex.keys()):
        raise ValueError(
            f"Head bindings in {hdir} missing required texture declarations for hair_mode={hair_mode!r}"
        )
    if hair_mode == "none" and "Hair.png" in bind_tex:
        raise ValueError(f"Head bindings in {hdir} declare Hair.png despite hair_mode='none'")
    delivered_tex_pngs = {p.name for p in hdir.glob("*.png") if not p.name.startswith("ue59_")}
    if not delivered_tex_pngs.issubset(bind_tex.keys()):
        extra_pngs = sorted(delivered_tex_pngs - set(bind_tex.keys()))
        raise ValueError(f"Head bundle {hdir} contains undeclared texture PNGs: {extra_pngs}")
    for fname in sorted(req_head_textures | set(bind_tex.keys())):
        fpath = hdir / str(fname)
        if not fpath.is_file() or fpath.stat().st_size == 0:
            raise FileNotFoundError(f"Missing or empty required TotalHead texture: {fpath}")

    lic_info = extract_and_validate_head_licenses(
        hdir, explicit_head_license, strict_production_license=strict_production_license
    )
    sha_map = asset.get("sha256")
    required_sha_keys = {
        "head.blend",
        "head.glb",
        "report.json",
        "bindings.json",
        *req_head_textures,
        *bind_tex.keys(),
        *delivered_tex_pngs,
    }
    if not isinstance(sha_map, dict) or not required_sha_keys.issubset(sha_map.keys()):
        missing_sha = sorted(required_sha_keys - set(sha_map.keys())) if isinstance(sha_map, dict) else sorted(required_sha_keys)
        raise ValueError(f"Head asset in {hdir} is missing required sha256 entries: {missing_sha}")
    if hair_mode == "none" and "Hair.png" in sha_map:
        raise ValueError(f"Head asset sha256 map in {hdir} tracks Hair.png despite hair_mode='none'")
    for fname, expected_sha in sha_map.items():
        fpath = hdir / str(fname)
        if not fpath.is_file():
            raise FileNotFoundError(f"Head asset hash-tracked file missing: {fpath}")
        if _sha256_file(fpath) != str(expected_sha):
            raise ValueError(f"Head asset SHA-256 mismatch for {fpath}")
    _verify_engine_status_evidence(hdir, asset, bindings, report, glb_sha256=str(sha_map["head.glb"]))
    return asset, bindings, report, lic_info


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def validate_body_asset_manifest(
    doc: dict[str, Any],
    *,
    strict_production_license: bool = False,
    geometry_aabb_m: tuple[np.ndarray, np.ndarray] | None = None,
) -> None:
    if doc.get("schema") != SCHEMA_BODY_ASSET:
        raise ValueError(f"Expected schema {SCHEMA_BODY_ASSET!r}, got {doc.get('schema')!r}")
    scope = "production_core" if strict_production_license else "asset_source"
    validate_license_gate(str(doc.get("source_license", "")), scope=scope)
    if doc.get("zero_master_reuse") is not True:
        raise ValueError("zero_master_reuse must be True")
    for sha_key in ("glb_sha256", "blend_sha256"):
        val = doc.get(sha_key)
        if not isinstance(val, str) or len(val) != 64:
            raise ValueError(f"Body manifest missing valid 64-hex {sha_key}")
    lo, hi = _validate_canonical_normalization(
        doc, "TotalBody asset manifest", geometry_aabb_m=geometry_aabb_m
    )
    _, sock, neck_world, _ = resolve_neck_socket_from_manifest(doc)
    if sock.get("owner") != "TotalBody" or sock.get("mate") != "TotalHead.Skin":
        raise ValueError("Body neck socket must declare owner='TotalBody' and mate='TotalHead.Skin'")
    if np.any(neck_world < lo[None, :] - 0.02) or np.any(neck_world > hi[None, :] + 0.02):
        raise ValueError("Body neck socket coordinates fall outside canonical_frame.normalization AABB")
    if "body_height_m" in doc:
        bh = doc["body_height_m"]
        if isinstance(bh, bool) or not isinstance(bh, (int, float)) or not np.isfinite(float(bh)):
            raise ValueError(f"Invalid body_height_m={bh!r}")
        if abs((float(hi[2]) - float(lo[2])) - float(bh)) > 0.05:
            raise ValueError(
                f"Body AABB height {(float(hi[2]) - float(lo[2])):.4f}m disagrees with body_height_m={float(bh):.4f}m"
            )
    sockets = doc.get("sockets", {})
    for req_sock in ("SOCKET_Ground", "SOCKET_Neck", "SOCKET_Pelvis", "SOCKET_Hand_L", "SOCKET_Hand_R"):
        if req_sock not in sockets:
            raise ValueError(f"Missing required socket {req_sock!r}")


def validate_character_asset_manifest(
    doc: dict[str, Any],
    *,
    strict_production_license: bool = False,
    geometry_aabb_m: tuple[np.ndarray, np.ndarray] | None = None,
) -> None:
    if doc.get("schema") != SCHEMA_CHARACTER_ASSET:
        raise ValueError(f"Expected schema {SCHEMA_CHARACTER_ASSET!r}, got {doc.get('schema')!r}")
    if doc.get("zero_master_reuse") is not True:
        raise ValueError("Assembled character manifest must declare zero_master_reuse=True")
    src_scope = "production_core" if strict_production_license else "asset_source"
    comp_scope = "production_core" if strict_production_license else "any"
    body_lic = doc.get("body_license")
    if not isinstance(body_lic, str) or not body_lic.strip():
        raise ValueError("Assembled character manifest is missing explicit body_license")
    validate_license_gate(body_lic, scope=src_scope)
    head_lic = doc.get("head_license")
    if not isinstance(head_lic, str) or not head_lic.strip():
        raise ValueError("Assembled character manifest is missing explicit head_license")
    validate_license_gate(head_lic, scope=src_scope)
    head_src_lics = doc.get("head_source_licenses")
    if not isinstance(head_src_lics, list) or not head_src_lics:
        raise ValueError("Assembled character manifest is missing explicit non-empty head_source_licenses")
    for lic in head_src_lics:
        validate_license_gate(str(lic), scope=src_scope)
    hair_mode = doc.get("hair_mode")
    if hair_mode not in ("auto_hairdeck", "external_glb", "none"):
        raise ValueError(f"Assembled character manifest has unsupported hair_mode={hair_mode!r}")
    hair_lics = doc.get("hair_licenses")
    if not isinstance(hair_lics, list) or (hair_mode != "none" and not hair_lics):
        raise ValueError(f"Assembled character manifest (hair_mode={hair_mode!r}) missing valid hair_licenses")
    for lic in hair_lics:
        validate_license_gate(str(lic), scope=comp_scope)
    head_lics = doc.get("head_licenses")
    if not isinstance(head_lics, list) or not head_lics:
        raise ValueError("Assembled character manifest is missing explicit non-empty head_licenses")
    for lic in head_lics:
        validate_license_gate(str(lic), scope=comp_scope)
    for sha_key in ("glb_sha256", "blend_sha256"):
        val = doc.get(sha_key)
        if not isinstance(val, str) or len(val) != 64:
            raise ValueError(f"Character manifest missing valid 64-hex {sha_key}")
    _validate_canonical_normalization(
        doc, "TotalCharacter asset manifest", geometry_aabb_m=geometry_aabb_m
    )
    parts = list(doc.get("parts", ()))
    req_parts: tuple[str, ...] = (
        ("Body", "Skin", "Eye_L", "Eye_R", "Eyebrow_Eyelash", "Oral")
        if hair_mode == "none"
        else ("Body", "Skin", "Eye_L", "Eye_R", "Eyebrow_Eyelash", "Oral", "Hair")
    )
    for req in req_parts:
        if req not in parts:
            raise ValueError(f"Assembled character (hair_mode={hair_mode!r}) is missing separated part {req!r}")
