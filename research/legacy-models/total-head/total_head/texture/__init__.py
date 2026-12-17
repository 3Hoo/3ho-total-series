"""Stage 5 Hybrid Anime Face Texture Baking & Procedural Face SDF Toon Shader Package."""

from importlib import import_module


def __getattr__(name):
    if name not in __all__:
        raise AttributeError(name)
    module = "apply_blender_shader" if name == "apply_textures_and_render_blender" else "anime_texture"
    return getattr(import_module(f".{module}", __name__), name)


__all__ = [
    "apply_textures_and_render_blender",
    "bake_hybrid_anime_textures",
    "dilate_uv_margins",
    "generate_procedural_face_sdf",
    "rasterize_uv_attributes",
]
