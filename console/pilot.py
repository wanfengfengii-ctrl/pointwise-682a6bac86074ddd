from dataclasses import dataclass

from console.shows import ShowConflict
from program.releases import load_release


SOURCE = 'source'
DESTINATION = 'destination'

PENDING = 'pending'
TRANSFERRED = 'transferred'
REJECTED = 'rejected'


class PilotConflict(ValueError):
    pass


@dataclass(frozen=True)
class PilotShow:
    show_id: str
    order_id: str
    slot_id: int
    cue_id: str
    source_device_id: str
    finish_device_id: str
    release_id: int


def initialize_pilot(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS pilot_shows (
            show_id TEXT PRIMARY KEY NOT NULL REFERENCES shows(show_id),
            order_id TEXT NOT NULL,
            slot_id INTEGER NOT NULL,
            cue_id TEXT NOT NULL,
            source_device_id TEXT NOT NULL,
            finish_device_id TEXT NOT NULL,
            release_id INTEGER NOT NULL
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS pilot_transfers (
            show_id TEXT NOT NULL PRIMARY KEY REFERENCES pilot_shows(show_id),
            transfer_id TEXT NOT NULL,
            state TEXT NOT NULL CHECK (state IN ('pending', 'transferred', 'rejected'))
        )
    ''')


def load_pilot_show(db, show_id: str) -> PilotShow | None:
    row = db.execute('SELECT * FROM pilot_shows WHERE show_id = ?', (show_id,)).fetchone()
    if row is None:
        return None
    return PilotShow(row['show_id'], row['order_id'], row['slot_id'], row['cue_id'],
                     row['source_device_id'], row['finish_device_id'], row['release_id'])


def require_pilot_show(db, show_id: str) -> PilotShow:
    pilot = load_pilot_show(db, show_id)
    if pilot is None:
        raise PilotConflict('the show is not a pilot show')
    return pilot


def create_pilot_show(db, show_id: str, release_id: int, slot_id: int, order_id: str,
                      device_id: str, finish_device_id: str) -> PilotShow:
    release = load_release(db, release_id)
    if release is None:
        raise PilotConflict('unknown release')
    cue = next((candidate for candidate in release.cues if candidate.slot_id == slot_id), None)
    if cue is None:
        raise PilotConflict('the pilot slot is not part of the frozen release')
    if cue.length < 2:
        raise PilotConflict('the pilot slot must span at least two beats')
    existing = load_pilot_show(db, show_id)
    fields = (release_id, slot_id, order_id, device_id, finish_device_id)
    if existing is not None:
        if (existing.release_id, existing.slot_id, existing.order_id,
                existing.source_device_id, existing.finish_device_id) != fields:
            raise ShowConflict('show_id is already bound to other pilot parameters')
        return existing
    db.execute('''
        INSERT INTO pilot_shows
            (show_id, order_id, slot_id, cue_id, source_device_id, finish_device_id, release_id)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (show_id, order_id, slot_id, cue.cue_id, device_id, finish_device_id, release_id))
    return load_pilot_show(db, show_id)


def load_transfer(db, show_id: str):
    return db.execute('SELECT * FROM pilot_transfers WHERE show_id = ?', (show_id,)).fetchone()


def save_transfer(db, show_id: str, transfer_id: str, state: str) -> None:
    db.execute('''
        INSERT INTO pilot_transfers (show_id, transfer_id, state) VALUES (?, ?, ?)
        ON CONFLICT(show_id) DO UPDATE SET transfer_id = excluded.transfer_id, state = excluded.state
    ''', (show_id, transfer_id, state))


def pilot_packet(pilot: PilotShow) -> dict:
    return {
        'release_id': pilot.release_id,
        'order_id': pilot.order_id,
        'cue_id': pilot.cue_id,
        'slot_id': pilot.slot_id,
    }
