from dataclasses import dataclass

from console.shows import load_show
from program.releases import load_release


@dataclass(frozen=True)
class FixedOrder:
    show_id: str
    order_id: str
    cue_id: str
    slot_id: int
    requested_slot_id: int | None
    handed_off: bool

    def for_device(self, release_id: int) -> dict:
        return {'release_id': release_id, 'order_id': self.order_id,
                'cue_id': self.cue_id, 'slot_id': self.slot_id}


class DispatchConflict(ValueError):
    pass


def initialize_orders(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS orders (
            show_id TEXT NOT NULL REFERENCES shows(show_id),
            order_id TEXT NOT NULL,
            cue_id TEXT NOT NULL,
            slot_id INTEGER NOT NULL,
            requested_slot_id INTEGER,
            handed_off INTEGER NOT NULL DEFAULT 0 CHECK (handed_off IN (0, 1)),
            PRIMARY KEY (show_id, order_id),
            UNIQUE (show_id, slot_id)
        )
    ''')


def load_order(db, show_id: str, order_id: str) -> FixedOrder | None:
    row = db.execute('SELECT * FROM orders WHERE show_id = ? AND order_id = ?',
                     (show_id, order_id)).fetchone()
    if row is None:
        return None
    return FixedOrder(show_id, order_id, row['cue_id'], row['slot_id'],
                      row['requested_slot_id'], bool(row['handed_off']))


def submit_fixed_order(db, show_id: str, order_id: str, cue_id: str,
                       requested_slot_id: int | None = None) -> FixedOrder:
    show = load_show(db, show_id)
    if show.installation is None:
        raise DispatchConflict('the device installation has not been confirmed')
    existing = load_order(db, show_id, order_id)
    if existing is not None:
        if (existing.cue_id, existing.requested_slot_id) != (cue_id, requested_slot_id):
            raise DispatchConflict('order_id is already bound to other parameters')
        return existing

    release = load_release(db, show.release_id)
    cue = release.cue_for(cue_id, requested_slot_id)
    if cue is None:
        raise DispatchConflict('cue is absent or needs a matching slot_id in this release')
    claimed = db.execute('SELECT 1 FROM orders WHERE show_id = ? AND slot_id = ?',
                         (show_id, cue.slot_id)).fetchone()
    if claimed is not None:
        raise DispatchConflict('the frozen slot already has an order')
    db.execute('''
        INSERT INTO orders (show_id, order_id, cue_id, slot_id, requested_slot_id)
        VALUES (?, ?, ?, ?, ?)
    ''', (show_id, order_id, cue_id, cue.slot_id, requested_slot_id))
    return load_order(db, show_id, order_id)


def confirm_order_handoff(db, order: FixedOrder) -> FixedOrder:
    db.execute('UPDATE orders SET handed_off = 1 WHERE show_id = ? AND order_id = ?',
               (order.show_id, order.order_id))
    return load_order(db, order.show_id, order.order_id)
