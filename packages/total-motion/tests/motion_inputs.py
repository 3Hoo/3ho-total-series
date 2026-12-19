import json
from hashlib import sha256


def sample(count=30):
    names = [f"j{i}" for i in range(count)]
    rest = {"rotation_xyzw": [[0, 0, 0, 1]] * count, "translation_m": [[0, 0, 0]] * count}
    return {
        "schema": "total.motion.clip/1",
        "source": {"format": "keyframes", "version": "1"},
        "axes": {"up": "+Z", "front": "-Y", "unit": "m"},
        "skeleton": {"names": names, "parents": [1, -1] + [1] * (count - 2)},
        "rest": rest,
        "time_s": [0, 0.03, 0.09],
        "local": {k: [v] * 3 for k, v in rest.items()},
        "contacts": {"j0": [True, True, False]},
        "channels": {"blink": [0, 0.5, 1]},
    }


def record(*parents):
    return {
        "kind": "derived" if parents else "licensed",
        "license": "CC0-1.0",
        "usage": "production",
        "evidence": "reviewed source",
        "parents": list(parents),
    }


def write(path, obj):
    path.write_text(json.dumps(obj), encoding="utf-8")
    return path


def digest(path):
    return sha256(path.read_bytes()).hexdigest()
