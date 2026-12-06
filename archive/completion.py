from dataclasses import dataclass

from console.receipts import ReceivedReceipt
from program.model import Release


@dataclass(frozen=True)
class CompletionReport:
    missing: tuple[str, ...]
    missing_slots: tuple[int, ...]
    matched: tuple[ReceivedReceipt, ...]


def calculate_completion(release: Release, show_id: str,
                         received: tuple[ReceivedReceipt, ...]) -> CompletionReport:
    by_slot = {entry.slot_id: entry for entry in received if entry.show_id == show_id}
    missing, missing_slots, matched = [], [], []
    for cue in release.cues:
        entry = by_slot.get(cue.slot_id)
        if entry is None:
            missing.append(cue.cue_id)
            missing_slots.append(cue.slot_id)
            continue
        evidence = entry.evidence
        expected_origin = (show_id, release.release_id, release.codebook.codebook_id,
                           entry.order_id, cue.slot_id, cue.cue_id)
        recorded_origin = tuple(evidence.get(key) for key in
                                ('show_id', 'release_id', 'codebook_id', 'order_id', 'slot_id', 'cue_id'))
        if recorded_origin != expected_origin:
            missing.append(cue.cue_id)
            missing_slots.append(cue.slot_id)
        else:
            matched.append(entry)
    return CompletionReport(tuple(missing), tuple(missing_slots), tuple(matched))
