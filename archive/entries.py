from dataclasses import dataclass

from archive.completion import CompletionReport
from program.model import CueWindow, Release


@dataclass(frozen=True)
class BookEntry:
    slot_id: int
    cue_id: str
    code: str
    window: CueWindow
    start_beat: int
    end_beat: int
    receipt: dict


def build_book_entries(release: Release, report: CompletionReport) -> tuple[BookEntry, ...]:
    if report.missing:
        raise ValueError('cannot build a sealed book with missing cues')
    return tuple(
        BookEntry(cue.slot_id, cue.cue_id, cue.code, cue.window,
                  cue.start_beat, cue.end_beat, received.evidence)
        for cue, received in zip(release.cues, report.matched, strict=True)
    )
