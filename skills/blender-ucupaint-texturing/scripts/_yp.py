"""_yp - shared helpers: load Ucupaint, read its live API, set its context, dump yp state.

Nothing here hardcodes Ucupaint operator names or enum values; they are read from
the installed version at runtime so Ucupaint/Blender updates are followed automatically.
"""
import inspect
import pathlib
import re
import sys

import addon_utils
import bpy

# Reuse blender-skills' script contract (run(**kw) -> dict, @@JSON@@ CLI output).
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]
                       / "blender-skills" / "blender-core" / "scripts"))
import _bpyx  # noqa: E402,F401

SNAPSHOT = pathlib.Path(__file__).resolve().parents[1] / "references" / "api-snapshot.json"


def ensure():
    """Enable the installed Ucupaint (any extension repo). Returns {module, version}."""
    mods = [m for m in addon_utils.modules() if m.__name__.split(".")[-1] == "ucupaint"]
    if not mods:
        raise RuntimeError("Ucupaint is not installed - see SKILL.md 'Setup'")
    m = mods[0]
    if not addon_utils.check(m.__name__)[1]:
        # default_set: Ucupaint reads its own entry in preferences.addons
        addon_utils.enable(m.__name__, default_set=True)
    ver = addon_utils.module_bl_info(m).get("version")
    return {"module": m.__name__, "version": ".".join(map(str, ver)) if ver else None}


def env():
    return {"blender": bpy.app.version_string, "ucupaint": ensure()}


def ops():
    """{'wm.y_new_layer': <op>, ...} for every Ucupaint operator (prefix y_, any category)."""
    out = {}
    for cat in dir(bpy.ops):
        mod = getattr(bpy.ops, cat)
        for n in dir(mod):
            if n.startswith("y_"):
                out[f"{cat}.{n}"] = getattr(mod, n)
    return out


def resolve_op(name):
    table = ops()
    if name in table:
        return name, table[name]
    hits = [k for k in table if k.split(".", 1)[1] == name]
    if len(hits) != 1:
        raise KeyError(f"operator {name!r} not found (or ambiguous: {hits}); run yp_describe.py")
    return hits[0], table[hits[0]]


def op_context(op_id):
    """Context members the operator reads that Blender doesn't provide (Ucupaint's panels set
    them with context_pointer_set, e.g. parent/layer/mask). Pass them via yp_call ctx."""
    cat, name = op_id.split(".", 1)
    cls = getattr(bpy.types, f"{cat.upper()}_OT_{name}", None)
    try:
        src = inspect.getsource(cls)
    except (TypeError, OSError):
        return None
    return sorted(n for n in set(re.findall(r"context\.(\w+)", src)) if not hasattr(bpy.context, n))


def resolve_ctx(ctx, tree):
    """{'parent': 'yp.layers[0].channels[2]', 'layer_ui': 'ypui.layer_ui'} -> objects.
    'yp...' resolves on the Ucupaint node tree, anything else on the window manager."""
    out = {}
    for k, path in (ctx or {}).items():
        root = tree if path.startswith("yp.") else bpy.context.window_manager
        out[k] = root.path_resolve(path)
    return out


def is_id(struct):
    while struct:
        if struct.identifier == "ID":
            return True
        struct = struct.base
    return False


def prop_sig(p):
    """Compact signature used for API diffing. Empty enum = dynamic (items come from a callback)."""
    if p.type == "ENUM":
        ids = [i.identifier for i in p.enum_items]
        return f"ENUM[{','.join(ids)}]" if ids else "ENUM(dynamic)"
    if p.type in ("POINTER", "COLLECTION"):
        return f"{p.type}:{p.fixed_type.identifier}"
    n = getattr(p, "array_length", 0)
    return f"{p.type}[{n}]" if n else p.type


def _default(p):
    if p.type == "ENUM":
        return set(p.default_flag) if p.is_enum_flag else p.default
    if p.type in ("POINTER", "COLLECTION"):
        return None
    return tuple(p.default_array) if getattr(p, "array_length", 0) else p.default


def op_props(op, detail=False):
    out = {}
    for p in op.get_rna_type().properties:
        if p.identifier == "rna_type":
            continue
        out[p.identifier] = ({"sig": prop_sig(p), "default": _default(p), "desc": p.description}
                             if detail else prop_sig(p))
    return out


def yp_types():
    """Signatures of Ucupaint's data model, walked from the `yp*` pointers on ID types."""
    roots = [p.fixed_type for T in (bpy.types.ShaderNodeTree, bpy.types.Material,
                                    bpy.types.Object, bpy.types.Scene)
             for p in T.bl_rna.properties if p.identifier.startswith("yp") and p.type == "POINTER"]
    seen, stack = {}, roots
    while stack:
        t = stack.pop()
        if t.identifier in seen:
            continue
        seen[t.identifier] = props = {}
        for p in t.properties:
            if p.identifier == "rna_type":
                continue
            props[p.identifier] = prop_sig(p)
            if p.type in ("POINTER", "COLLECTION") and not is_id(p.fixed_type):
                stack.append(p.fixed_type)
    return seen


def signature():
    return {"env": env(),
            "ops": {k: op_props(v) for k, v in sorted(ops().items())},
            "types": yp_types()}


def diff(old, new):
    out = {}
    for sec in ("ops", "types"):
        o, n = old.get(sec, {}), new[sec]
        d = {"added": sorted(n.keys() - o.keys()), "removed": sorted(o.keys() - n.keys()), "changed": {}}
        for k in sorted(o.keys() & n.keys()):
            if o[k] != n[k]:
                d["changed"][k] = {p: [o[k].get(p), n[k].get(p)]
                                   for p in sorted(o[k].keys() | n[k].keys()) if o[k].get(p) != n[k].get(p)}
        if d["added"] or d["removed"] or d["changed"]:
            out[sec] = d
    return out


# ---------------------------------------------------------------- context & state

def yp_nodes(mat):
    return [n for n in mat.node_tree.nodes
            if n.type == "GROUP" and n.node_tree and n.node_tree.yp.is_ypaint_node] if mat and mat.node_tree else []


def focus(ob, mat=None, node=None):
    """Make Ucupaint target ob/mat/node: it reads the active object, its active material
    and that material's active node (common.get_active_ypaint_node)."""
    _bpyx.object_mode()
    _bpyx.select_only([ob], ob)
    if mat is not None:
        names = [s.material.name if s.material else None for s in ob.material_slots]
        if mat.name not in names:
            raise KeyError(f"material {mat.name!r} is not on {ob.name!r}: {names}")
        ob.active_material_index = names.index(mat.name)
    mat = ob.active_material
    nodes = yp_nodes(mat)
    if node:
        nodes = [n for n in nodes if n.name == node] or None
        if not nodes:
            raise KeyError(f"Ucupaint node {node!r} not in {mat.name!r}")
    if nodes:
        mat.node_tree.nodes.active = nodes[0]
    return mat, (nodes[0] if nodes else None)


def sync_ui():
    """Ucupaint mirrors the active layer into wm.ypui only while its panel draws; some
    operators index that mirror (e.g. ypui.layer_ui.masks). Run its sync before calling.
    Best effort: ui.update_yp_ui is internal, so a missing function is skipped."""
    fn = getattr(sys.modules.get(ensure()["module"] + ".ui"), "update_yp_ui", None)
    if fn:
        bpy.context.window_manager.ypui.need_update = True
        fn()
    return bool(fn)


def view3d_override():
    """Ucupaint's bake code reads context.space_data (expects a 3D View), which is None in
    MCP timers and headless runs. Borrow a VIEW_3D area so those operators work there too."""
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                region = next(r for r in area.regions if r.type == "WINDOW")
                return {"window": win, "screen": win.screen, "area": area, "region": region}
    return {}


def _plain(v):
    """bpy arrays/vectors -> lists so results are JSON-safe in MCP and CLI alike."""
    if isinstance(v, float):
        return round(v, 4)
    if hasattr(v, "__len__") and not isinstance(v, str):
        return [_plain(x) for x in v]
    return v


def _norm(v):
    if isinstance(v, float):
        return round(v, 5)
    if isinstance(v, (set, frozenset)):
        return tuple(sorted(v))
    if hasattr(v, "__len__") and not isinstance(v, str):
        return tuple(_norm(x) for x in v)
    return v


def _source_values(node):
    if node.inputs:
        return {i.name: _plain(i.default_value) for i in node.inputs
                if not i.is_linked and hasattr(i, "default_value")}
    # RGB / Value nodes keep their value on the output
    return {o.name: _plain(o.default_value) for o in node.outputs if hasattr(o, "default_value")}


def dump(s, tree):
    """Non-default RNA values of a yp struct, recursively. Non-name strings are skipped:
    they are Ucupaint's internal node references. `group_node`/`source` are Ucupaint
    internals used to expose the editable source node; if renamed, yp_describe's diff flags it."""
    out = {}
    sub = tree
    gn = getattr(s, "group_node", "")
    if gn and gn in tree.nodes and tree.nodes[gn].node_tree:
        sub = tree.nodes[gn].node_tree
    src = getattr(s, "source", "")
    if isinstance(src, str) and src:
        n = sub.nodes.get(src) or tree.nodes.get(src)
        if n:
            out["source_node"] = {"tree": n.id_data.name, "node": n.name, "type": n.bl_idname,
                                  "values": _source_values(n)}
    for p in s.bl_rna.properties:
        k = p.identifier
        if k == "rna_type":
            continue
        v = getattr(s, k, None)
        if p.type == "COLLECTION":
            if len(v):
                out[k] = [i.name for i in v] if is_id(p.fixed_type) else [dump(i, sub) for i in v]
        elif p.type == "POINTER":
            if v is not None:
                d = v.name if is_id(p.fixed_type) else dump(v, sub)
                if d:
                    out[k] = d
        elif p.type == "STRING":
            if v and (k == "name" or k.endswith("_name")):
                out[k] = v
            elif v:
                # Color ramps (layer/mask modifiers) are user-tuned values living in nodes
                n = sub.nodes.get(v) or tree.nodes.get(v)
                if n and n.bl_idname == "ShaderNodeValToRGB":
                    out[k] = {"tree": n.id_data.name, "node": n.name,
                              "ramp": [_plain((e.position, *e.color)) for e in n.color_ramp.elements]}
        elif _norm(v) != _norm(_default(p)):
            out[k] = sorted(v) if isinstance(v, set) else _plain(v)
    return out


def stack(mat):
    # Unlinked inputs of the Ucupaint node = channel base values (the 'Base Layer')
    return {n.name: {"base_values": {i.name: _plain(i.default_value) for i in n.inputs
                                      if not i.is_linked and hasattr(i, "default_value")},
                     **dump(n.node_tree.yp, n.node_tree)} for n in yp_nodes(mat)}
