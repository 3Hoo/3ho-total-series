"""Python entry points for the same operations exposed by the material commands."""

from pathlib import Path

from .assembly import calibrate as _calibrate
from .definition import define as _define, export_recipe as _export, preview


def define(mesh, *, out, spec=None, textures=None, source_license=None, **settings):
    if textures is not None:
        settings["texture_set"] = textures
    return _define(dict(glb=mesh, source_license=source_license, spec={} if spec is None else spec, **settings), Path(out))


def render(*, out, mesh=None, material=None, **settings):
    if (mesh is None) == (material is None):
        raise ValueError("Specify one mesh or material")
    if mesh is not None:
        return define(mesh, out=out, **settings)
    return preview(dict(material=material, **settings), Path(out))


def calibrate(assembly, *, out):
    return _calibrate(assembly, Path(out))


def export_recipe(material, *, out):
    return _export(dict(material=material), Path(out))
