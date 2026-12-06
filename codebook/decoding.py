from collections.abc import Iterable

from codebook.model import FrozenCodebook


def decode_fixed_sequence(codebook: FrozenCodebook, vibrations: Iterable[str]) -> str | None:
    received = ''.join(vibrations)
    for entry in codebook.entries:
        if entry.code == received:
            return entry.cue_id
    return None
