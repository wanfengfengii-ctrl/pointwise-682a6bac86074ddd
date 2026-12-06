from dataclasses import dataclass

from program.model import ScheduledCue


@dataclass(frozen=True)
class TickOutput:
    show_id: str
    beat: int
    order_id: str | None
    vibration: str | None


@dataclass(frozen=True)
class ActualVibration:
    beat: int
    vibration: str


def fixed_vibration_at(cue: ScheduledCue, beat: int) -> str | None:
    if cue.start_beat <= beat <= cue.end_beat:
        return cue.code[beat - cue.start_beat]
    return None


def record_tick_output(db, output: TickOutput) -> None:
    db.execute('INSERT INTO tick_outputs (show_id, beat, order_id, vibration) VALUES (?, ?, ?, ?)',
               (output.show_id, output.beat, output.order_id, output.vibration))


def read_tick_output(db, show_id: str, beat: int) -> TickOutput | None:
    row = db.execute('SELECT order_id, vibration FROM tick_outputs WHERE show_id = ? AND beat = ?',
                     (show_id, beat)).fetchone()
    if row is None:
        return None
    return TickOutput(show_id, beat, row['order_id'], row['vibration'])


def read_order_vibrations(db, show_id: str, order_id: str) -> tuple[ActualVibration, ...]:
    rows = db.execute('''
        SELECT beat, vibration FROM tick_outputs
        WHERE show_id = ? AND order_id = ? AND vibration IS NOT NULL ORDER BY beat
    ''', (show_id, order_id))
    return tuple(ActualVibration(row['beat'], row['vibration']) for row in rows)
