from dataclasses import dataclass

from device.install import load_installation
from device.output import TickOutput, fixed_vibration_at, read_tick_output, record_tick_output
from device.pilot import PendingBeat, decide_finish_beat, load_pilot
from device.receipts import DeviceFirstReceipt, receipts_formed_at, record_completed_receipt
from device.storage import device_transaction


class TickConflict(ValueError):
    pass


@dataclass(frozen=True)
class TickResult:
    output: TickOutput
    receipts: tuple[DeviceFirstReceipt, ...]


def accept_fixed_order(db, show_id: str, release_id: int, order_id: str,
                       cue_id: str, slot_id: int) -> dict:
    with device_transaction(db):
        show = load_installation(db, show_id)
        if release_id != show.release.release_id:
            raise TickConflict('order refers to a different release')
        cue = show.release.cue_for(cue_id, slot_id)
        if cue is None:
            raise TickConflict('order does not identify a frozen slot')
        reply = {'show_id': show_id, 'release_id': release_id, 'order_id': order_id,
                 'cue_id': cue_id, 'slot_id': slot_id, 'status': 'accepted'}
        existing = db.execute('''
            SELECT cue_id, slot_id FROM fixed_orders WHERE show_id = ? AND order_id = ?
        ''', (show_id, order_id)).fetchone()
        if existing is not None:
            if (existing['cue_id'], existing['slot_id']) != (cue_id, slot_id):
                raise TickConflict('order_id is already bound to other parameters')
            return reply
        if show.current_beat >= cue.start_beat:
            raise TickConflict('the frozen starting beat has already advanced')
        claimed = db.execute('SELECT 1 FROM fixed_orders WHERE show_id = ? AND slot_id = ?',
                             (show_id, slot_id)).fetchone()
        if claimed is not None:
            raise TickConflict('the frozen slot already has an order')
        db.execute('INSERT INTO fixed_orders (show_id, order_id, slot_id, cue_id) VALUES (?, ?, ?, ?)',
                   (show_id, order_id, slot_id, cue_id))
        return reply


def advance_tick(db, show_id: str, beat: int) -> TickResult:
    if type(beat) is not int or beat <= 0:
        raise TickConflict('beat must be a positive integer')
    with device_transaction(db):
        show = load_installation(db, show_id)
        if beat <= show.current_beat:
            output = read_tick_output(db, show_id, beat)
            if output is None:
                raise RuntimeError('advanced beat is missing from the output ledger')
            return TickResult(output, receipts_formed_at(db, show_id, beat))
        if beat != show.current_beat + 1:
            raise TickConflict(f'expected beat {show.current_beat + 1}')

        pilot = load_pilot(db, show_id)
        if pilot is not None:
            output, receipt = _advance_pilot_tick(db, show, pilot, beat)
            db.execute('UPDATE installations SET current_beat = ? WHERE show_id = ?', (beat, show_id))
            return TickResult(output, (receipt,) if receipt is not None else ())

        cue = next((candidate for candidate in show.release.cues
                    if candidate.start_beat <= beat <= candidate.end_beat), None)
        order = None
        if cue is not None:
            order = db.execute('SELECT order_id FROM fixed_orders WHERE show_id = ? AND slot_id = ?',
                               (show_id, cue.slot_id)).fetchone()
        if order is None:
            output = TickOutput(show_id, beat, None, None)
        else:
            output = TickOutput(show_id, beat, order['order_id'], fixed_vibration_at(cue, beat))
        record_tick_output(db, output)
        receipt = None
        if order is not None and beat == cue.end_beat:
            receipt = record_completed_receipt(db, show, cue, order['order_id'])
        db.execute('UPDATE installations SET current_beat = ? WHERE show_id = ?', (beat, show_id))
        return TickResult(output, (receipt,) if receipt is not None else ())


def _advance_pilot_tick(db, show, pilot, beat: int):
    cue = show.release.cue_for(pilot.cue_id, pilot.slot_id)
    is_slot_beat = cue is not None and cue.start_beat <= beat <= cue.end_beat
    if not is_slot_beat:
        return TickOutput(show.receipt.show_id, beat, None, None), None

    if beat == pilot.finish_beat:
        try:
            vibration = decide_finish_beat(db, pilot, beat)
        except PendingBeat:
            # The beat stays unoccupied; the caller retries the same beat later.
            raise
    else:
        vibration = fixed_vibration_at(cue, beat)

    # Silent beats keep both order_id and vibration null, matching the tick ledger constraint.
    order_id = pilot.order_id if vibration is not None else None
    output = TickOutput(show.receipt.show_id, beat, order_id, vibration)
    record_tick_output(db, output)
    receipt = None
    if vibration is not None and beat == cue.end_beat:
        receipt = record_completed_receipt(db, show, cue, pilot.order_id)
    return output, receipt
