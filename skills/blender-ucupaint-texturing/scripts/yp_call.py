"""Call a Ucupaint operator with the context it expects, then return the material's layer stack.

  --object SM_Crate [--material M_Crate] [--node <yp node>] [--op wm.y_new_layer --args '{"type":"COLOR"}']
  No --op: only dump the stack. --out writes the stack JSON (iteration snapshot for human-edit diffing).
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _yp  # noqa: E402
from _bpyx import cli, parser  # noqa: E402

import bpy  # noqa: E402


def run(object=None, material=None, node=None, op=None, args=None, ctx=None, out=None, dump=True, **_):
    _yp.ensure()
    ob = bpy.data.objects.get(object) if object else bpy.context.view_layer.objects.active
    if ob is None:
        raise KeyError(f"object {object!r} not found")
    mat = bpy.data.materials[material] if material else None
    mat, ypnode = _yp.focus(ob, mat, node)
    res = {"ok": True, "object": ob.name, "material": mat.name if mat else None}

    if op:
        op_id, fn = _yp.resolve_op(op)
        kw = json.loads(args) if isinstance(args, str) else (args or {})
        extra = _yp.resolve_ctx(json.loads(ctx) if isinstance(ctx, str) else ctx,
                                ypnode.node_tree if ypnode else None)
        # No object/selection overrides: focus() set the real selection, and Ucupaint's bakes
        # swap the active/selected objects to temp copies, which a pinned override would hide.
        with bpy.context.temp_override(**_yp.view3d_override(), **extra):
            _yp.sync_ui()
            result = fn(**kw)
        res.update(op=op_id, result=sorted(result), ok="FINISHED" in result)
        mat = ob.active_material  # quick setup may have created it
        res["material"] = mat.name if mat else None

    if dump and mat:
        res["stack"] = _yp.stack(mat)
        if out:
            path = bpy.path.abspath(out)
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(res["stack"], f, indent=1, default=_yp._bpyx._default)
            res["written"] = path
    return res


if __name__ == "__main__":
    p = parser(__doc__)
    p.add_argument("--object")
    p.add_argument("--material")
    p.add_argument("--node", help="Ucupaint group node name, when a material has several")
    p.add_argument("--op", help="operator id, e.g. wm.y_new_layer (or y_new_layer)")
    p.add_argument("--args", default="{}", help="operator kwargs as JSON")
    p.add_argument("--ctx", default=None,
                   help='UI context members as JSON, e.g. {"parent":"yp.layers[0].channels[2]"} (see needs_ctx)')
    p.add_argument("--out", help="write the stack JSON here (// = relative to the .blend)")
    p.add_argument("--no-dump", dest="dump", action="store_false")
    p.add_argument("--save", default=None, help="save .blend after the call")
    cli(run, p)
