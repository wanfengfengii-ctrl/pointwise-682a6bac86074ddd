from dataclasses import dataclass

from codebook.model import FrozenCodebook


@dataclass(frozen=True)
class CueWindow:
    start: int
    end: int


@dataclass(frozen=True)
class ProgramCue:
    cue_id: str
    window: CueWindow


@dataclass(frozen=True)
class ScheduledCue:
    slot_id: int
    cue_id: str
    code: str
    window: CueWindow
    start_beat: int
    end_beat: int

    @property
    def length(self) -> int:
        return len(self.code)


@dataclass(frozen=True)
class Preview:
    preview_id: int
    codebook: FrozenCodebook
    cues: tuple[ScheduledCue, ...]


@dataclass(frozen=True)
class Release:
    release_id: int
    preview_id: int
    codebook: FrozenCodebook
    cues: tuple[ScheduledCue, ...]

    def cue_for(self, cue_id: str, slot_id: int | None = None) -> ScheduledCue | None:
        matches = [cue for cue in self.cues if cue.cue_id == cue_id
                   and (slot_id is None or cue.slot_id == slot_id)]
        return matches[0] if len(matches) == 1 else None
