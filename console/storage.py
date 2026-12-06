import sqlite3
from contextlib import contextmanager


def open_console_database(path):
    db = sqlite3.connect(path, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    return db


@contextmanager
def console_transaction(db):
    db.execute('BEGIN IMMEDIATE')
    with db:
        yield


def initialize_console_database(db):
    from archive.sealing import initialize_books
    from codebook.catalog import initialize_catalog
    from console.dispatch import initialize_orders
    from console.pilot import initialize_pilot
    from console.receipts import initialize_received_receipts
    from console.shows import initialize_shows
    from program.planning import initialize_previews
    from program.releases import initialize_releases

    with console_transaction(db):
        initialize_catalog(db)
        initialize_previews(db)
        initialize_releases(db)
        initialize_shows(db)
        initialize_orders(db)
        initialize_received_receipts(db)
        initialize_pilot(db)
        initialize_books(db)
