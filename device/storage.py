import sqlite3
from contextlib import contextmanager


def open_device_database(path):
    db = sqlite3.connect(path, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    return db


def initialize_device_database(db):
    db.executescript('''
        BEGIN IMMEDIATE;
        CREATE TABLE IF NOT EXISTS installations (
            installation_id INTEGER PRIMARY KEY,
            show_id TEXT NOT NULL UNIQUE,
            device_id TEXT NOT NULL,
            release_id INTEGER NOT NULL,
            snapshot TEXT NOT NULL,
            current_beat INTEGER NOT NULL DEFAULT 0 CHECK (current_beat >= 0)
        );
        CREATE TABLE IF NOT EXISTS fixed_orders (
            show_id TEXT NOT NULL REFERENCES installations(show_id),
            order_id TEXT NOT NULL,
            slot_id INTEGER NOT NULL,
            cue_id TEXT NOT NULL,
            PRIMARY KEY (show_id, order_id),
            UNIQUE (show_id, slot_id)
        );
        CREATE TABLE IF NOT EXISTS tick_outputs (
            show_id TEXT NOT NULL REFERENCES installations(show_id),
            beat INTEGER NOT NULL CHECK (beat > 0),
            order_id TEXT,
            vibration TEXT CHECK (vibration IN ('S', 'L')),
            CHECK ((order_id IS NULL) = (vibration IS NULL)),
            PRIMARY KEY (show_id, beat),
            FOREIGN KEY (show_id, order_id) REFERENCES fixed_orders(show_id, order_id)
        );
        CREATE TABLE IF NOT EXISTS first_receipts (
            show_id TEXT NOT NULL,
            order_id TEXT NOT NULL,
            formed_at INTEGER NOT NULL,
            evidence TEXT NOT NULL,
            PRIMARY KEY (show_id, order_id),
            UNIQUE (show_id, formed_at),
            FOREIGN KEY (show_id, order_id) REFERENCES fixed_orders(show_id, order_id),
            FOREIGN KEY (show_id, formed_at) REFERENCES tick_outputs(show_id, beat)
        );
        COMMIT;
    ''')


@contextmanager
def device_transaction(db):
    db.execute('BEGIN IMMEDIATE')
    with db:
        yield
