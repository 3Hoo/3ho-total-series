"""List the installed Ucupaint's operators/data model and diff them against the saved API snapshot.

  (no args)            env + {operator: description} + api_diff vs references/api-snapshot.json
  --ops 'wm.y_new_*'   full properties (signature, default, description) of matching operators,
                       plus needs_ctx: UI context members to pass via yp_call --ctx
  --types              yp data model signatures (ShaderNodeTree.yp, layers, masks, channels ...)
  --update-snapshot    overwrite the snapshot with the current API (after reviewing the diff)
"""
import fnmatch
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _yp  # noqa: E402
from _bpyx import cli, parser  # noqa: E402


def run(ops=None, types=False, update_snapshot=False, **_):
    out = {"ok": True, "env": _yp.env()}  # env() enables Ucupaint; must precede ops()
    table = _yp.ops()
    if ops:
        out["ops"] = {k: {"label": op.get_rna_type().name, "desc": op.get_rna_type().description,
                          "needs_ctx": _yp.op_context(k), "props": _yp.op_props(op, detail=True)}
                      for k, op in sorted(table.items())
                      if any(fnmatch.fnmatch(k, pat) or fnmatch.fnmatch(k.split(".", 1)[1], pat) for pat in ops)}
    else:
        out["ops"] = {k: op.get_rna_type().description for k, op in sorted(table.items())}
    if types:
        out["types"] = _yp.yp_types()

    sig = _yp.signature()
    if _yp.SNAPSHOT.exists():
        old = json.loads(_yp.SNAPSHOT.read_text(encoding="utf-8"))
        out["api_diff"] = _yp.diff(old, sig)
        out["snapshot_env"] = old.get("env")
    else:
        out["api_diff"] = None
    if update_snapshot or not _yp.SNAPSHOT.exists():
        _yp.SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
        _yp.SNAPSHOT.write_text(json.dumps(sig, indent=1, default=str), encoding="utf-8")
        out["snapshot_written"] = str(_yp.SNAPSHOT)
    return out


if __name__ == "__main__":
    p = parser(__doc__)
    p.add_argument("--ops", nargs="*", default=None, help="fnmatch patterns, e.g. 'y_bake*'")
    p.add_argument("--types", action="store_true")
    p.add_argument("--update-snapshot", action="store_true")
    cli(run, p)
