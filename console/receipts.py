import json
from dataclasses import dataclass

from console.dispatch import FixedOrder


@dataclass(frozen=True)
class ReceivedReceipt:
    show_id: str
    order_id: str
    slot_id: int
    evidence: dict


def initialize_received_receipts(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS received_receipts (
            show_id TEXT NOT NULL,
            order_id TEXT NOT NULL,
            slot_id INTEGER NOT NULL,
            evidence TEXT NOT NULL,
            PRIMARY KEY (show_id, order_id),
            UNIQUE (show_id, slot_id),
            FOREIGN KEY (show_id, order_id) REFERENCES orders(show_id, order_id)
        )
    ''')


def _from_row(row):
    return ReceivedReceipt(row['show_id'], row['order_id'], row['slot_id'], json.loads(row['evidence']))


def record_received_receipt(db, order: FixedOrder, evidence: dict) -> ReceivedReceipt:
    db.execute('''
        INSERT INTO received_receipts (show_id, order_id, slot_id, evidence)
        VALUES (?, ?, ?, ?) ON CONFLICT (show_id, order_id) DO NOTHING
    ''', (order.show_id, order.order_id, order.slot_id, json.dumps(evidence, ensure_ascii=False)))
    return find_received_receipt(db, order.show_id, order.order_id)


def find_received_receipt(db, show_id: str, order_id: str) -> ReceivedReceipt | None:
    row = db.execute('SELECT * FROM received_receipts WHERE show_id = ? AND order_id = ?',
                     (show_id, order_id)).fetchone()
    return _from_row(row) if row is not None else None


def list_received_receipts(db, show_id: str) -> tuple[ReceivedReceipt, ...]:
    rows = db.execute('SELECT * FROM received_receipts WHERE show_id = ? ORDER BY slot_id',
                      (show_id,))
    return tuple(_from_row(row) for row in rows)
