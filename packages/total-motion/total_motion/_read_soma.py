"""Run in a factory Blender process for the pinned SOMA reference only."""

import json
import sys
from pathlib import Path

import numpy as np
from pxr import Usd, UsdGeom, UsdSkel


def read(path):
    stage = Usd.Stage.Open(path)
    skeleton, = [UsdSkel.Skeleton(p) for p in stage.Traverse() if p.IsA(UsdSkel.Skeleton)]
    paths = skeleton.GetJointsAttr().Get()
    scale = UsdGeom.GetStageMetersPerUnit(stage)
    if UsdGeom.GetStageUpAxis(stage) != "Y" or not np.allclose(skeleton.ComputeLocalToWorldTransform(0), np.eye(4)):
        raise ValueError("unexpected SOMA basis")
    rest = np.asarray(skeleton.GetRestTransformsAttr().Get()).transpose(0, 2, 1)
    bind = np.asarray(skeleton.GetBindTransformsAttr().Get()).transpose(0, 2, 1)
    return {
        "names": [str(n).split("/")[-1] for n in paths],
        "parents": list(UsdSkel.Topology(paths).GetParentIndices()),
        "translation_m": (rest[:, :3, 3] * scale).tolist(),
        "rest": rest[:, :3, :3].tolist(),
        "bind": bind[:, :3, :3].tolist(),
    }


if __name__ == "__main__":
    Path(sys.argv[-1]).write_text(json.dumps(read(sys.argv[-2]), allow_nan=False), encoding="utf-8")
