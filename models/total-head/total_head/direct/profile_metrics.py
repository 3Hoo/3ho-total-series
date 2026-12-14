"""Use an independent grid of 47 measurements on the final controls."""

import numpy as np

from .contour_metrics import run
from .profile_fit import OUT
from .transfer import BASE, read


def evaluate():
    from .fit_profile import devrow

    rows = [devrow(i) for i in range(224, 256)]
    x, y, s = [np.stack(a) for a in zip(*rows, strict=True)]
    if not np.array_equal(s[::2], s[1::2]) or len(np.unique(s, axis=0)) != 16:
        raise ValueError("Unmatched settings")
    with np.load(OUT / "six/model.npz") as z:
        pred = (x @ z["matrix"] + z["bias"]).clip(z["low"], z["high"])
    mean = np.array(read(OUT / "six/training.json")["gabby_mean"])
    return {
        k: float(abs(y - a).mean())
        for k, a in [
            ("model", pred),
            ("constant", mean),
            ("permuted", np.roll(pred, 2, axis=0)),
        ]
    }


if __name__ == "__main__":
    run(OUT, BASE / "contour", evaluate)
