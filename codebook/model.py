from dataclasses import dataclass


VIBRATION_SYMBOLS = frozenset({'S', 'L'})


@dataclass(frozen=True)
class CodeEntry:
    cue_id: str
    code: str


@dataclass(frozen=True)
class CodebookDraft:
    entries: tuple[CodeEntry, ...]


@dataclass(frozen=True)
class FrozenCodebook:
    codebook_id: int
    entries: tuple[CodeEntry, ...]

    def code_for(self, cue_id: str) -> str | None:
        for entry in self.entries:
            if entry.cue_id == cue_id:
                return entry.code
        return None
