import json
from dataclasses import asdict, dataclass

from archive.completion import calculate_completion
from archive.entries import build_book_entries
from console.receipts import list_received_receipts
from console.shows import load_show
from console.storage import console_transaction
from program.releases import load_release


@dataclass(frozen=True)
class CloseResult:
    status: str
    missing: tuple[str, ...]
    missing_slots: tuple[int, ...]
    book_id: int | None


def initialize_books(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS books (
            book_id INTEGER PRIMARY KEY,
            show_id TEXT NOT NULL UNIQUE REFERENCES shows(show_id),
            snapshot TEXT NOT NULL
        )
    ''')


def close_show(db, show_id: str) -> CloseResult:
    with console_transaction(db):
        show = load_show(db, show_id)
        existing = db.execute('SELECT book_id FROM books WHERE show_id = ?', (show_id,)).fetchone()
        if existing is not None:
            return CloseResult('sealed', (), (), existing['book_id'])

        release = load_release(db, show.release_id)
        report = calculate_completion(release, show_id, list_received_receipts(db, show_id))
        if report.missing:
            return CloseResult('incomplete', report.missing, report.missing_slots, None)

        entries = build_book_entries(release, report)
        row = db.execute('INSERT INTO books (show_id, snapshot) VALUES (?, ?)', (show_id, '{}'))
        book_id = row.lastrowid
        snapshot = {
            'book_id': book_id,
            'show_id': show_id,
            'device_id': show.device_id,
            'release_id': release.release_id,
            'preview_id': release.preview_id,
            'codebook_id': release.codebook.codebook_id,
            'entries': [asdict(entry) for entry in entries],
        }
        db.execute('UPDATE books SET snapshot = ? WHERE book_id = ?',
                   (json.dumps(snapshot, ensure_ascii=False), book_id))
        return CloseResult('sealed', (), (), book_id)
