from dataclasses import dataclass

from device.install import load_installation
from device.output import read_order_vibrations
from device.storage import device_transaction


SOURCE = 'source'
DESTINATION = 'destination'

PENDING = 'pending'
TRANSFERRED = 'transferred'
REJECTED = 'rejected'


class PilotConflict(ValueError):
    pass


class PendingBeat(LookupError):
    pass


@dataclass(frozen=True)
class PilotRegistration:
    show_id: str
    order_id: str
    slot_id: int
    cue_id: str
    release_id: int
    role: str
    finish_beat: int
    transfer_state: str | None

    @property
    def transferred(self) -> bool:
        return self.transfer_state == TRANSFERRED


def initialize_pilot(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS pilot_registrations (
            show_id TEXT NOT NULL UNIQUE REFERENCES installations(show_id),
            order_id TEXT NOT NULL,
            slot_id INTEGER NOT NULL,
            cue_id TEXT NOT NULL,
            release_id INTEGER NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('source', 'destination')),
            finish_beat INTEGER NOT NULL CHECK (finish_beat >= 1),
            PRIMARY KEY (show_id, order_id)
        );
        CREATE TABLE IF NOT EXISTS pilot_transfers (
            show_id TEXT NOT NULL PRIMARY KEY REFERENCES pilot_registrations(show_id),
            transfer_id TEXT NOT NULL,
            state TEXT NOT NULL CHECK (state IN ('pending', 'transferred', 'rejected'))
        );
    ''')


def load_pilot(db, show_id: str) -> PilotRegistration | None:
    row = db.execute('SELECT * FROM pilot_registrations WHERE show_id = ?', (show_id,)).fetchone()
    if row is None:
        return None
    transfer = db.execute('SELECT state FROM pilot_transfers WHERE show_id = ?', (show_id,)).fetchone()
    return PilotRegistration(row['show_id'], row['order_id'], row['slot_id'], row['cue_id'],
                             row['release_id'], row['role'], row['finish_beat'],
                             transfer['state'] if transfer is not None else None)


def _cue_for(show, cue_id: str, slot_id: int):
    cue = show.release.cue_for(cue_id, slot_id)
    if cue is None:
        raise PilotConflict('pilot slot is not part of the installed release')
    return cue


def register_pilot(db, show_id: str, release_id: int, order_id: str,
                   cue_id: str, slot_id: int, role: str) -> dict:
    if role not in (SOURCE, DESTINATION):
        raise PilotConflict('pilot role must be source or destination')
    with device_transaction(db):
        show = load_installation(db, show_id)
        if release_id != show.release.release_id:
            raise PilotConflict('pilot registration refers to a different release')
        cue = _cue_for(show, cue_id, slot_id)
        if cue.length < 2:
            raise PilotConflict('the pilot slot must span at least two beats')
        reply = {'show_id': show_id, 'release_id': release_id, 'order_id': order_id,
                 'cue_id': cue_id, 'slot_id': slot_id, 'role': role, 'status': 'registered'}
        existing = db.execute('SELECT * FROM pilot_registrations WHERE show_id = ?', (show_id,)).fetchone()
        if existing is not None:
            if (existing['order_id'], existing['slot_id'], existing['cue_id'],
                    existing['role']) != (order_id, slot_id, cue_id, role):
                raise PilotConflict('the show already carries a different pilot registration')
            return reply
        db.execute('''
            INSERT INTO pilot_registrations
                (show_id, order_id, slot_id, cue_id, release_id, role, finish_beat)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (show_id, order_id, slot_id, cue_id, release_id, role, cue.end_beat))
        return reply


def transfer_state(db, show_id: str) -> str | None:
    row = db.execute('SELECT state FROM pilot_transfers WHERE show_id = ?', (show_id,)).fetchone()
    return row['state'] if row is not None else None


def prepare_transfer(db, show_id: str, transfer_id: str) -> dict:
    """Read-only check: report whether a transfer can proceed without occupying the finish beat."""
    with device_transaction(db):
        pilot = load_pilot(db, show_id)
        if pilot is None:
            raise PilotConflict('the show has no pilot registration')
        existing = db.execute('SELECT * FROM pilot_transfers WHERE show_id = ?', (show_id,)).fetchone()
        if existing is not None:
            if existing['transfer_id'] != transfer_id:
                raise PilotConflict('another transfer is already in progress for this show')
            if existing['state'] in (TRANSFERRED, REJECTED, PENDING):
                return {'show_id': show_id, 'transfer_id': transfer_id, 'state': existing['state']}
        if not _prefix_ready(db, pilot) or _finish_submitted(db, pilot):
            return {'show_id': show_id, 'transfer_id': transfer_id, 'state': REJECTED,
                    'reason': 'finish beat already decided'}
        return {'show_id': show_id, 'transfer_id': transfer_id, 'state': 'undecided'}


def arm_transfer(db, show_id: str, transfer_id: str) -> dict:
    """Park the finish beat by recording a pending transfer after both pads passed the check."""
    with device_transaction(db):
        pilot = load_pilot(db, show_id)
        if pilot is None:
            raise PilotConflict('the show has no pilot registration')
        existing = db.execute('SELECT * FROM pilot_transfers WHERE show_id = ?', (show_id,)).fetchone()
        if existing is not None:
            if existing['transfer_id'] != transfer_id:
                raise PilotConflict('another transfer is already in progress for this show')
            if existing['state'] in (TRANSFERRED, REJECTED, PENDING):
                return {'show_id': show_id, 'transfer_id': transfer_id, 'state': existing['state']}
        if not _prefix_ready(db, pilot) or _finish_submitted(db, pilot):
            db.execute('''
                INSERT INTO pilot_transfers (show_id, transfer_id, state) VALUES (?, ?, ?)
                ON CONFLICT(show_id) DO UPDATE SET transfer_id = excluded.transfer_id, state = excluded.state
            ''', (show_id, transfer_id, REJECTED))
            return {'show_id': show_id, 'transfer_id': transfer_id, 'state': REJECTED}
        db.execute('''
            INSERT INTO pilot_transfers (show_id, transfer_id, state) VALUES (?, ?, ?)
            ON CONFLICT(show_id) DO UPDATE SET transfer_id = excluded.transfer_id, state = excluded.state
        ''', (show_id, transfer_id, PENDING))
        return {'show_id': show_id, 'transfer_id': transfer_id, 'state': PENDING}


def _slot_start(db, pilot: PilotRegistration) -> int:
    show = load_installation(db, pilot.show_id)
    cue = show.release.cue_for(pilot.cue_id, pilot.slot_id)
    return cue.start_beat


def _prefix_ready(db, pilot: PilotRegistration) -> bool:
    prefix = read_order_vibrations(db, show_id=pilot.show_id, order_id=pilot.order_id)
    return tuple(part.beat for part in prefix) == tuple(
        range(_slot_start(db, pilot), pilot.finish_beat))


def _finish_submitted(db, pilot: PilotRegistration) -> bool:
    return db.execute('SELECT 1 FROM tick_outputs WHERE show_id = ? AND beat = ?',
                      (pilot.show_id, pilot.finish_beat)).fetchone() is not None


def commit_transfer(db, show_id: str, transfer_id: str) -> dict:
    with device_transaction(db):
        row = db.execute('SELECT * FROM pilot_transfers WHERE show_id = ?', (show_id,)).fetchone()
        if row is not None and row['transfer_id'] != transfer_id:
            raise PilotConflict('the transfer id does not match the armed transfer')
        if row is not None and row['state'] == TRANSFERRED:
            return {'show_id': show_id, 'transfer_id': transfer_id, 'state': TRANSFERRED}
        if row is not None and row['state'] == REJECTED:
            return {'show_id': show_id, 'transfer_id': transfer_id, 'state': REJECTED}
        pilot = load_pilot(db, show_id)
        if _finish_submitted(db, pilot):
            db.execute('''
                INSERT INTO pilot_transfers (show_id, transfer_id, state) VALUES (?, ?, ?)
                ON CONFLICT(show_id) DO UPDATE SET transfer_id = excluded.transfer_id, state = excluded.state
            ''', (show_id, transfer_id, REJECTED))
            return {'show_id': show_id, 'transfer_id': transfer_id, 'state': REJECTED}
        db.execute('''
            INSERT INTO pilot_transfers (show_id, transfer_id, state) VALUES (?, ?, ?)
            ON CONFLICT(show_id) DO UPDATE SET transfer_id = excluded.transfer_id, state = excluded.state
        ''', (show_id, transfer_id, TRANSFERRED))
        return {'show_id': show_id, 'transfer_id': transfer_id, 'state': TRANSFERRED}


def pilot_status(db, show_id: str) -> dict:
    pilot = load_pilot(db, show_id)
    if pilot is None:
        raise PilotConflict('the show has no pilot registration')
    beats = [{'beat': part.beat, 'vibration': part.vibration}
             for part in read_order_vibrations(db, show_id, pilot.order_id)]
    finish_row = db.execute('''
        SELECT vibration FROM tick_outputs WHERE show_id = ? AND beat = ?
    ''', (show_id, pilot.finish_beat)).fetchone()
    return {
        'show_id': show_id,
        'order_id': pilot.order_id,
        'slot_id': pilot.slot_id,
        'role': pilot.role,
        'transfer_state': pilot.transfer_state,
        'finish_beat': pilot.finish_beat,
        'finish_submitted': finish_row is not None,
        'finish_vibration': None if finish_row is None else finish_row['vibration'],
        'beats': beats,
    }


def decide_finish_beat(db, pilot: PilotRegistration, beat: int) -> str | None:
    """Return the vibration for a pilot finish beat, or raise PendingBeat to park the beat."""
    state = transfer_state(db, pilot.show_id)
    if state == PENDING:
        raise PendingBeat('the finish outcome is still being verified')
    if state == TRANSFERRED:
        return _code_symbol(db, pilot, beat) if pilot.role == DESTINATION else None
    # No transfer decided yet: the source keeps its original finish, the destination stays silent.
    return _code_symbol(db, pilot, beat) if pilot.role == SOURCE else None


def _code_symbol(db, pilot: PilotRegistration, beat: int) -> str | None:
    show = load_installation(db, pilot.show_id)
    cue = show.release.cue_for(pilot.cue_id, pilot.slot_id)
    if cue is not None and cue.start_beat <= beat <= cue.end_beat:
        return cue.code[beat - cue.start_beat]
    return None
