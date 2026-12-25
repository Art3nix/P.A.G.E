"""Cutting a long recording into pieces that the listening model can take."""

import numpy as np
from numpy.typing import NDArray

LONGEST_PIECE = 8.0
"""Seconds. Moonshine fails on more than about 9.2, silence around the words included, and
sherpa-onnx then returns no text instead of an error."""
_LOOK_BACK = 3.0
"""How many seconds before the longest piece ends to look for a pause."""
_PAUSE = 0.1

type Sound = NDArray[np.floating]


def short_pieces(sound: Sound, rate: int) -> list[Sound]:
    """Cut where it is quietest, which is most likely between two words. Nothing is left out."""
    longest, pause = int(LONGEST_PIECE * rate), int(_PAUSE * rate)
    pieces: list[Sound] = []
    while len(sound) > longest:
        start = longest - int(_LOOK_BACK * rate)
        power = np.square(sound[start:longest], dtype=np.float64)
        total = np.concatenate(([0.0], np.cumsum(power)))
        quietest = int(np.argmin(total[pause:] - total[:-pause]))
        cut = start + quietest + pause // 2
        pieces.append(sound[:cut])
        sound = sound[cut:]
    return [*pieces, sound]


def joined(texts: list[str]) -> str:
    """One text from the texts of the pieces.

    The model ends each piece with a full stop, but "a quarter. To five" is not the same as "a
    quarter to five". So all of these but the last go.
    """
    heard = [text for text in texts if text]
    return " ".join([*(text.removesuffix(".") for text in heard[:-1]), *heard[-1:]])
