"""Making a generated voice pleasant to hear: a softer "s", and quieter hiss."""

import numpy as np
from numpy.typing import NDArray

type Samples = NDArray[np.float32]

_WINDOW_SECONDS = 0.023
_SHARP_FROM, _SHARP_FULLY = 3500, 5000
"""An "s" lives above these frequencies, in hertz. In between, the effect grows."""
_SHARP_LIMIT = 0.1
"""How strong sharp sounds may be, as a part of the average power of the speech."""
_SHARP_KEPT = 1 / 3
"""How much of what is above that limit stays, counted in decibels."""
_QUIET_PART = 5
"""The quietest percent of the sound, which holds no speech, shows what the hiss is like."""
_HISS_REMOVED = 2.0
_LEAST_KEPT = 0.25
"""Removing hiss completely would leave a warbling sound."""
_NEXT_TO = np.array([0.25, 0.5, 0.25])


def soften(samples: Samples, rate: int) -> Samples:
    """Return the same speech with less hiss and weaker sharp sounds. The length stays the same."""
    step = int(rate * _WINDOW_SECONDS / 2)
    size = 2 * step
    if len(samples) < size or not np.any(samples):
        return samples
    window = np.sqrt(np.hanning(size + 1)[:-1])
    padded = np.pad(samples, (step, size + step))
    count = (len(padded) - size) // step + 1
    starts = np.arange(count) * step
    parts = np.lib.stride_tricks.sliding_window_view(padded, size)[starts] * window
    spectrum = np.fft.rfft(parts)
    power = np.abs(spectrum) ** 2
    spectrum *= _without_hiss(power) * _without_sharpness(power, np.fft.rfftfreq(size, 1 / rate))
    made = np.fft.irfft(spectrum, size) * window
    out = np.zeros(len(padded))
    for start, part in zip(starts, made, strict=True):
        out[start : start + size] += part
    return out[step : step + len(samples)].astype(np.float32)


def _without_hiss(power: NDArray[np.float64]) -> NDArray[np.float64]:
    """How much of each frequency to keep at each moment, judged by the quietest moments."""
    loudness = power.sum(axis=1)
    sounding = loudness > loudness.max() * 1e-9  # Complete silence tells nothing about the hiss.
    quiet = loudness <= np.percentile(loudness[sounding], _QUIET_PART)
    hiss = power[quiet & sounding].mean(axis=0)
    kept = 1 - _HISS_REMOVED * hiss / np.maximum(power, 1e-12)
    kept = np.sqrt(np.clip(kept, _LEAST_KEPT**2, 1))
    for axis in (0, 1):  # Neighbours change together, or the rest of the hiss would twinkle.
        kept = np.apply_along_axis(_smooth, axis, kept)
    return kept


def _smooth(line: NDArray[np.float64]) -> NDArray[np.float64]:
    return np.convolve(np.pad(line, 1, mode="edge"), _NEXT_TO, mode="valid")


def _without_sharpness(
    power: NDArray[np.float64], frequencies: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Turn down the high frequencies, only in the moments in which they are too strong."""
    sharp = power[:, frequencies >= _SHARP_FROM].sum(axis=1)
    limit = _SHARP_LIMIT * power.sum(axis=1).mean()
    excess = np.maximum(sharp / limit, 1)
    kept = excess ** ((_SHARP_KEPT - 1) / 2)
    share = np.clip((frequencies - _SHARP_FROM) / (_SHARP_FULLY - _SHARP_FROM), 0, 1)
    return kept[:, None] ** share
