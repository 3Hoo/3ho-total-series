"""Stage 4 Automatic Facial Rigging Package (Landmarks, Anatomical Skinning, and Blender Pose/GLB Baking)."""

from importlib import import_module


def __getattr__(name):
    if name not in __all__:
        raise AttributeError(name)
    module = {"detect_facial_landmarks": "landmarks", "build_facial_rig_blender": "build_rig_blender"}.get(
        name, "skinning"
    )
    return getattr(import_module(f".{module}", __name__), name)


__all__ = [
    "STANDARD_EXPR_CHANNELS",
    "build_facial_rig_blender",
    "compute_rig_bones_and_weights",
    "detect_facial_landmarks",
]
