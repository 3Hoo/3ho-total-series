import numpy as np


_SIGNALS = {"ao", "curvature", "z"}


def _number(value, field):
    if (isinstance(value, (bool, np.bool_, np.timedelta64))
            or not isinstance(value, (int, float, np.integer, np.floating))):
        raise ValueError(f"{field} must be a finite real number")
    if isinstance(value, (int, np.integer)):
        return int(value)
    if not np.isfinite(value):
        raise ValueError(f"{field} must be a finite real number")
    return value


def _integer_coordinates(values, shift):
    def coordinate(value):
        numerator, denominator = value.as_integer_ratio()
        return numerator << (shift - (denominator.bit_length() - 1))

    return np.frompyfunc(coordinate, 1, 1)(values)


def _parse_stops(stops, signal_dtype):
    if not isinstance(stops, list) or len(stops) < 2:
        raise ValueError("stops must be a list of at least two pairs")
    positions, colors = [], []
    for stop in stops:
        if not isinstance(stop, list) or len(stop) != 2:
            raise ValueError("each stop must be a [position, RGB] pair")
        position, rgb = stop
        if not isinstance(rgb, list) or len(rgb) != 3:
            raise ValueError("stop RGB must have three channels")
        positions.append(_number(position, "stop position"))
        color = [_number(channel, "stop RGB channel") for channel in rgb]
        if any(not 0 <= channel <= 1 for channel in color):
            raise ValueError("stop RGB channels must be in [0, 1]")
        colors.append(color)
    dtype = np.result_type(signal_dtype, np.float64, *(type(x) for x in positions))
    info = np.finfo(dtype)
    max_exact_integer = 1 << (info.nmant + 1)
    needs_exact = any(abs(x) > max_exact_integer for x in positions
                      if isinstance(x, int) or signal_dtype.kind in "iu")
    shift = None
    if needs_exact:
        # A common integer scale preserves unit differences at large coordinates.
        shift = info.nmant - info.minexp
        knots = _integer_coordinates(np.asarray(positions, dtype=object), shift)
    else:
        knots = np.asarray(positions, dtype=dtype)
    if not (knots[1:] > knots[:-1]).all():
        raise ValueError("stop positions must strictly increase")
    return knots, np.asarray(colors, dtype=np.float64), shift


def _interpolate(values, knots, colors, shift):
    if shift is not None:
        values = _integer_coordinates(values, shift)
    values = np.clip(values, knots[0], knots[-1])
    lower = np.clip(np.searchsorted(knots, values, side="right") - 1, 0, len(knots) - 2)
    left, right = knots[lower], knots[lower + 1]
    if shift is None:
        # Halve large endpoints before subtracting to keep wide intervals finite.
        half_max = np.finfo(knots.dtype).max / 2
        scale = np.where((left < -half_max) | (right > half_max), 0.5, 1.0)
        left = left * scale
        values = values * scale
        right = right * scale
    weight = (values - left) / (right - left)
    if shift is not None:
        weight = weight.astype(np.float64)
    weight = weight[:, None]
    return (1 - weight) * colors[lower] + weight * colors[lower + 1]


def apply_ramps(base_rgb, signals, valid, ramps) -> np.ndarray:
    if (not isinstance(base_rgb, np.ndarray) or base_rgb.dtype != np.uint8
            or base_rgb.ndim != 3 or base_rgb.shape[2] != 3):
        raise ValueError("base_rgb must be an H×W×3 uint8 array")
    shape = base_rgb.shape[:2]
    if not isinstance(valid, np.ndarray) or valid.dtype != np.bool_ or valid.shape != shape:
        raise ValueError("valid must be an H×W bool array")
    if not isinstance(signals, dict) or signals.keys() - _SIGNALS:
        raise ValueError("signals must be a dict of ao, curvature or z arrays")
    for name, values in signals.items():
        if (not isinstance(values, np.ndarray) or values.shape != shape
                or values.dtype.kind not in "iuf" or not np.isfinite(values).all()):
            raise ValueError(f"signal {name} must be a finite H×W real array")
    if not isinstance(ramps, list) or not ramps:
        raise ValueError("ramps must be a nonempty list")

    active = []
    seen = set()
    for ramp in ramps:
        if not isinstance(ramp, dict) or ramp.keys() != {"signal", "stops", "strength"}:
            raise ValueError("each ramp must have exactly signal, stops and strength")
        name = ramp["signal"]
        if not isinstance(name, str) or name not in signals or name in seen:
            raise ValueError("ramp signals must be supported, supplied and unique")
        seen.add(name)
        knots, colors, shift = _parse_stops(ramp["stops"], signals[name].dtype)
        strength = _number(ramp["strength"], "strength")
        if not 0 <= strength <= 1:
            raise ValueError("strength must be in [0, 1]")
        if strength:
            active.append((signals[name], knots, colors, shift, strength))

    result = base_rgb.copy()
    if not active or not valid.any():
        return result

    srgb = base_rgb[valid] / 255.0
    linear = np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)
    for values, knots, colors, shift, strength in active:
        target = _interpolate(values[valid], knots, colors, shift)
        linear = (1 - strength) * linear + strength * target

    encoded = np.where(linear <= 0.0031308, 12.92 * linear, 1.055 * linear ** (1 / 2.4) - 0.055)
    result[valid] = np.rint(np.clip(encoded, 0, 1) * 255).astype(np.uint8)
    return result
