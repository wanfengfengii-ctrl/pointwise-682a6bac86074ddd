import json

from console.dispatch import confirm_order_handoff, load_order
from console.receipts import find_received_receipt, record_received_receipt
from console.shows import load_show
from console.storage import console_transaction
from program.releases import load_release


class ReceiptConflict(ValueError):
    pass


class UnknownOrder(LookupError):
    pass


def _assert_evidence(release, order, evidence):
    cue = release.cue_for(order.cue_id, order.slot_id)
    expected = {
        'show_id': order.show_id,
        'order_id': order.order_id,
        'release_id': release.release_id,
        'codebook_id': release.codebook.codebook_id,
        'slot_id': cue.slot_id,
        'cue_id': cue.cue_id,
        'decoded_cue_id': cue.cue_id,
        'formed_at': cue.end_beat,
        'beats': [{'beat': cue.start_beat + offset, 'vibration': symbol}
                  for offset, symbol in enumerate(cue.code)],
    }
    # JSON comparison keeps booleans distinct from numeric identities and beats.
    if json.dumps(evidence, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ReceiptConflict('device receipt does not match the frozen order and its beats')


def reconcile_fixed_order(db, show_id: str, order_id: str, fetch_first_receipt):
    show = load_show(db, show_id)
    order = load_order(db, show_id, order_id)
    if order is None:
        raise UnknownOrder('unknown order')
    cached = find_received_receipt(db, show_id, order_id)
    if cached is not None:
        return cached

    evidence = fetch_first_receipt(show_id, order_id)
    if evidence is None:
        return find_received_receipt(db, show_id, order_id)
    _assert_evidence(load_release(db, show.release_id), order, evidence)
    with console_transaction(db):
        received = record_received_receipt(db, order, evidence)
        confirm_order_handoff(db, order)
        return received
