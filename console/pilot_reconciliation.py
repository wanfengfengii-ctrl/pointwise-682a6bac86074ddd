import json
from dataclasses import dataclass

from console.pilot import TRANSFERRED, PilotConflict, load_pilot_show, load_transfer
from console.receipts import find_received_receipt, record_received_receipt
from console.storage import console_transaction
from program.releases import load_release


class PilotReceiptConflict(ValueError):
    pass


def _pads(server, pilot):
    return (pilot.source_device_id, pilot.finish_device_id)


def reconcile_pilot_order(db, server, show_id: str, order_id: str):
    pilot = load_pilot_show(db, show_id)
    if pilot is None or pilot.order_id != order_id:
        return None
    cached = find_received_receipt(db, show_id, order_id)
    if cached is not None:
        return cached

    states = {}
    for pad_id in _pads(server, pilot):
        state = server.pilot_devices[pad_id].pilot_status(show_id)
        if state is None:
            return None
        states[pad_id] = state

    if not all(state['finish_submitted'] for state in states.values()):
        return None

    release = load_release(db, pilot.release_id)
    cue = next(candidate for candidate in release.cues if candidate.slot_id == pilot.slot_id)
    winner = None
    evidence = None
    for pad_id, state in states.items():
        if state['finish_vibration'] is not None:
            if winner is not None:
                raise PilotReceiptConflict('more than one pad completed the pilot cue')
            winner = pad_id
            receipt = server.pilot_devices[pad_id].fetch_first_receipt(show_id, order_id)
            if receipt is None:
                return None
            evidence = receipt
    if winner is None:
        raise PilotReceiptConflict('no pad completed the pilot cue')

    _assert_evidence(release, pilot, cue, evidence)
    with console_transaction(db):
        record_received_receipt(
            db,
            type('PilotOrder', (), {
                'show_id': show_id, 'order_id': order_id, 'slot_id': pilot.slot_id})(),
            evidence)
    return find_received_receipt(db, show_id, order_id)


def _assert_evidence(release, pilot, cue, evidence):
    expected = {
        'show_id': pilot.show_id,
        'order_id': pilot.order_id,
        'release_id': release.release_id,
        'codebook_id': release.codebook.codebook_id,
        'slot_id': cue.slot_id,
        'cue_id': cue.cue_id,
        'decoded_cue_id': cue.cue_id,
        'formed_at': cue.end_beat,
        'beats': [{'beat': cue.start_beat + offset, 'vibration': symbol}
                  for offset, symbol in enumerate(cue.code)],
    }
    if json.dumps(evidence, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise PilotReceiptConflict('device receipt does not match the frozen pilot cue')


def build_pilot_book_snapshot(db, server, pilot, receipt):
    states = {}
    for pad_id in _pads(server, pilot):
        state = server.pilot_devices[pad_id].pilot_status(pilot.show_id)
        if state is None:
            raise PilotConflict(f'pad {pad_id} is not reachable')
        states[pad_id] = state
    record = load_transfer(db, pilot.show_id)
    transfer_id = record['transfer_id'] if record is not None and record['state'] == TRANSFERRED else None
    completion_device = next(
        pad_id for pad_id, state in states.items() if state['finish_vibration'] is not None)
    return {
        'slot_id': pilot.slot_id,
        'completion_device_id': completion_device,
        'transfer_id': transfer_id,
        'pads': {pad_id: state['beats'] for pad_id, state in states.items()},
        'receipt': receipt.evidence,
    }


@dataclass(frozen=True)
class PilotCloseResult:
    status: str
    missing: tuple[str, ...]
    missing_slots: tuple[int, ...]
    book_id: int | None


def close_pilot_show(db, server, show_id: str) -> PilotCloseResult:
    with console_transaction(db):
        pilot = load_pilot_show(db, show_id)
        if pilot is None:
            raise PilotConflict('the show is not a pilot show')
        existing = db.execute('SELECT book_id FROM books WHERE show_id = ?', (show_id,)).fetchone()
        if existing is not None:
            return PilotCloseResult('sealed', (), (), existing['book_id'])

        receipt = find_received_receipt(db, show_id, pilot.order_id)
        if receipt is None:
            return PilotCloseResult('incomplete', (pilot.cue_id,), (pilot.slot_id,), None)

        release = load_release(db, pilot.release_id)
        cue = next(candidate for candidate in release.cues if candidate.slot_id == pilot.slot_id)
        pilot_snapshot = build_pilot_book_snapshot(db, server, pilot, receipt)
        row = db.execute('INSERT INTO books (show_id, snapshot) VALUES (?, ?)', (show_id, '{}'))
        book_id = row.lastrowid
        snapshot = {
            'book_id': book_id,
            'show_id': show_id,
            'device_id': pilot.source_device_id,
            'release_id': release.release_id,
            'preview_id': release.preview_id,
            'codebook_id': release.codebook.codebook_id,
            'entries': [{
                'slot_id': cue.slot_id,
                'cue_id': cue.cue_id,
                'code': cue.code,
                'window': {'start': cue.window.start, 'end': cue.window.end},
                'start_beat': cue.start_beat,
                'end_beat': cue.end_beat,
                'receipt': receipt.evidence,
            }],
            'pilot': pilot_snapshot,
        }
        db.execute('UPDATE books SET snapshot = ? WHERE book_id = ?',
                   (json.dumps(snapshot, ensure_ascii=False), book_id))
        return PilotCloseResult('sealed', (), (), book_id)
