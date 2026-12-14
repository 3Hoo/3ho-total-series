import numpy as np

from total_head import contracts as c

from . import total_brow
from .cranium_sdf import Chart, CraniumSDF, Shell
from .total_eye import Eye


def assemble(meta, d):
    c.validate_constructive_m5_packet(meta, d)
    if meta["mouth_enabled"] is not False:
        raise ValueError("M5 phase 1 excludes oral generation")
    sdf = CraniumSDF(d)
    chart = Chart(meta, d, sdf)
    shell = Shell(chart)
    eyes = [Eye(i, d, chart) for i in range(meta["num_eyes"])]
    for eye in eyes:
        if eye.mode:
            shell.reserve(np.vstack([eye.upper, eye.lower]))
    shell.construct()
    parts = []
    j = 0
    for eye in eyes:
        parts.extend(eye.build(shell, j))
        j += int(eye.mode != 0)
    skin = shell.finish(d["skin_albedo_rgb"])
    parts.extend(total_brow.synthesize(chart, d, eyes))
    return [skin, *parts], eyes, chart
