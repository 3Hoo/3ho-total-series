"""Fit only on checked native training views, selecting the penalty on validation settings."""

from functools import lru_cache

from .aperture import moments
from .contour import CUT
from .eye_targets import mask, native
from .fit_orbital import train, validation
from .sagittal import ANGLES, LEVELS, OUT, centered, sections


@lru_cache(maxsize=180)
def labels(name, setting):
    v, t = native(name, setting)
    eye = moments(mask(v, t, res=960))[1]
    skin = v[t["Skin"].ravel()]
    chin = skin[skin[:, 1] < CUT[name], 2].min()
    return centered(sections(v, t, chin, eye)).ravel()


def run():
    from .fit_envelope import targets

    rows = list(targets())
    dev = validation(192, labels)
    fields = [f"height={z:.6f}, angle={a:g}" for z in LEVELS for a in ANGLES]
    for fold in ("six", "without_inspector"):
        train(fold, rows, dev, output=OUT, measure=labels, fields=fields)


if __name__ == "__main__":
    run()
