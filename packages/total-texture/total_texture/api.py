"""Direct Python calls use the same options and execution paths as the CLI."""

from pathlib import Path

from .bake import bake as _bake, repair_projection
from .decal import decal as _decal
from .gradient import gradient as _gradient
from .guides import guides as _guides


def guides(mesh, *, out, source_license, **options):
    return _guides(dict(glb=mesh, source_license=source_license, **options), Path(out))


def bake(mesh, *, out, guides, images, **options):
    return _bake(dict(glb=mesh, views=guides, images=images, **options), Path(out))


def repair(mesh, *, out, projection, **options):
    return repair_projection(dict(glb=mesh, projection=projection, **options), Path(out))


def gradient(mesh, *, out, ramps, textures=None, **options):
    if textures is not None:
        options["texture_set"] = textures
    return _gradient(dict(glb=mesh, ramps=ramps, **options), Path(out))


def decal(mesh, *, out, decal, textures=None, **options):
    if textures is not None:
        options["texture_set"] = textures
    return _decal(dict(glb=mesh, decal=decal, **options), Path(out))
