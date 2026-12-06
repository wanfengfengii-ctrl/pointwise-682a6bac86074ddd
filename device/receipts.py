import json
from dataclasses import asdict, dataclass

from codebook.decoding import decode_fixed_sequence
from device.install import InstalledShow
from device.output import ActualVibration, read_order_vibrations
from program.model import ScheduledCue


@dataclass(frozen=True)
class DeviceFirstReceipt:
    show_id: str
    order_id: str
    release_id: int
    codebook_id: int
    slot_id: int
    cue_id: str
    decoded_cue_id: str
    formed_at: int
    beats: tuple[ActualVibration, ...]


def _decode_receipt(text):
    value = json.loads(text)
    value['beats'] = tuple(ActualVibration(**beat) for beat in value['beats'])
    return DeviceFirstReceipt(**value)


def record_completed_receipt(db, show: InstalledShow, cue: ScheduledCue,
                             order_id: str) -> DeviceFirstReceipt | None:
    show_id = show.receipt.show_id
    existing = find_first_receipt(db, show_id, order_id)
    if existing is not None:
        return existing
    actual = read_order_vibrations(db, show_id, order_id)
    if tuple(part.beat for part in actual) != tuple(range(cue.start_beat, cue.end_beat + 1)):
        return None
    codebook = show.release.codebook
    decoded = decode_fixed_sequence(codebook, (part.vibration for part in actual))
    if decoded != cue.cue_id:
        return None
    receipt = DeviceFirstReceipt(show_id, order_id, show.release.release_id,
                                 codebook.codebook_id, cue.slot_id, cue.cue_id,
                                 decoded, cue.end_beat, actual)
    db.execute('''
        INSERT INTO first_receipts (show_id, order_id, formed_at, evidence) VALUES (?, ?, ?, ?)
    ''', (show_id, order_id, cue.end_beat, json.dumps(asdict(receipt), ensure_ascii=False)))
    return receipt


def find_first_receipt(db, show_id: str, order_id: str) -> DeviceFirstReceipt | None:
    row = db.execute('SELECT evidence FROM first_receipts WHERE show_id = ? AND order_id = ?',
                     (show_id, order_id)).fetchone()
    return _decode_receipt(row['evidence']) if row is not None else None


def receipts_formed_at(db, show_id: str, beat: int) -> tuple[DeviceFirstReceipt, ...]:
    rows = db.execute('SELECT evidence FROM first_receipts WHERE show_id = ? AND formed_at = ?',
                      (show_id, beat))
    return tuple(_decode_receipt(row['evidence']) for row in rows)
