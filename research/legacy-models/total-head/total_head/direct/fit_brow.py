"""Predict independent left and right brow shapes and local image coverage."""

from functools import lru_cache

import numpy as np

from .aperture import moments
from .brow import OUT, measure, normalize, profile
from .eye_targets import mask, native
from .fit_orbital import train, validation
from .transfer import BASE, read, slots


@lru_cache(maxsize=180)
def labels(name, setting):
    v, t = native(name, setting)
    eye = moments(mask(v, t, res=960))[1]
    skin = v[np.unique(t["Skin"])]
    span = abs(
        skin[
            (skin[:, 1] > 0.06)
            & ((skin[:, 2] > -0.05) if name == "einar_groom" else True),
            0,
        ]
    ).max()
    if name == "einar_groom":
        strands = slots(v, read(BASE / name / "source.json")["parts"])
        return normalize(
            [profile(strands["Brow." + s]) for s in ("L", "R")], eye, span
        ).ravel()
    return measure(v, t, eye, span).ravel()


def run():
    from .fit_envelope import targets

    rows = list(targets())
    dev = validation(192, labels)
    attrs = [
        "inner",
        "outer",
        *[f"z{j}" for j in range(15)],
        *[f"thickness{j}" for j in range(15)],
    ]
    for fold in ("six", "without_inspector"):
        train(
            fold,
            rows,
            dev,
            output=OUT,
            measure=labels,
            fields=[s + "_" + a for s in ("L", "R") for a in attrs],
        )


if __name__ == "__main__":
    run()
