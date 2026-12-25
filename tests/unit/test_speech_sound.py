"""Softening a voice, on invented sounds."""

import numpy as np

from page.adapters.speech.sound import Samples, soften

RATE = 22050
PART = RATE // 2


def _loudness(samples: Samples) -> float:
    inner = samples[PART // 5 : -PART // 5]  # Away from the edges, where two sounds mix.
    return float(20 * np.log10(np.sqrt(np.mean(inner**2))))


def _speech() -> Samples:
    """A vowel, a sharp "s" and a pause, all with a little hiss."""
    random = np.random.default_rng(1)
    time = np.arange(PART) / RATE
    vowel = 0.3 * np.sin(2 * np.pi * 220 * time)
    noise = np.fft.rfft(random.normal(size=PART))
    noise[np.fft.rfftfreq(PART, 1 / RATE) < 6000] = 0
    sharp = np.fft.irfft(noise, PART)
    sharp *= 0.3 / np.sqrt(np.mean(sharp**2))
    sound = np.concatenate([vowel, sharp, np.zeros(PART)])
    return (sound + random.normal(scale=0.003, size=len(sound))).astype(np.float32)


def test_a_sharp_s_and_hiss_get_weaker_and_the_rest_stays() -> None:
    before = _speech()
    after = soften(before, RATE)
    assert after.shape == before.shape
    changes = [
        _loudness(after[start : start + PART]) - _loudness(before[start : start + PART])
        for start in (0, PART, 2 * PART)
    ]
    assert abs(changes[0]) < 0.2
    assert -9 < changes[1] < -5
    assert changes[2] < -6


def test_silence_and_very_short_sounds_pass() -> None:
    assert not soften(np.zeros(RATE, dtype=np.float32), RATE).any()
    assert len(soften(np.ones(3, dtype=np.float32), RATE)) == 3
    assert len(soften(np.zeros(0, dtype=np.float32), RATE)) == 0
