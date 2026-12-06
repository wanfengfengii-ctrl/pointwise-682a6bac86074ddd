import json


class UnknownBook(LookupError):
    pass


def load_sealed_book(db, book_id: int) -> dict:
    row = db.execute('SELECT snapshot FROM books WHERE book_id = ?', (book_id,)).fetchone()
    if row is None:
        raise UnknownBook('unknown book')
    return json.loads(row['snapshot'])
