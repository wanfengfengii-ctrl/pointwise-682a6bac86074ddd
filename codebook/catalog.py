import json
from dataclasses import asdict

from codebook.model import CodebookDraft, CodeEntry, FrozenCodebook
from codebook.validation import validate_codebook


def initialize_catalog(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS codebooks (
            codebook_id INTEGER PRIMARY KEY,
            entries TEXT NOT NULL
        )
    ''')


def finalize_codebook(db, draft: CodebookDraft) -> FrozenCodebook:
    validate_codebook(draft)
    entries = json.dumps([asdict(entry) for entry in draft.entries], ensure_ascii=False)
    cursor = db.execute('INSERT INTO codebooks (entries) VALUES (?)', (entries,))
    return FrozenCodebook(cursor.lastrowid, draft.entries)


def load_codebook(db, codebook_id: int) -> FrozenCodebook | None:
    row = db.execute('SELECT entries FROM codebooks WHERE codebook_id = ?', (codebook_id,)).fetchone()
    if row is None:
        return None
    entries = tuple(CodeEntry(**entry) for entry in json.loads(row['entries']))
    return FrozenCodebook(codebook_id, entries)
