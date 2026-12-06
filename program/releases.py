import json

from program.model import Release
from program.planning import decode_plan, encode_plan, load_preview


class UnknownPreview(LookupError):
    pass


def initialize_releases(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS releases (
            release_id INTEGER PRIMARY KEY,
            preview_id INTEGER NOT NULL REFERENCES previews(preview_id),
            snapshot TEXT NOT NULL
        )
    ''')


def freeze_release(db, preview_id: int) -> Release:
    preview = load_preview(db, preview_id)
    if preview is None:
        raise UnknownPreview('unknown preview')
    snapshot = json.dumps(encode_plan(preview.codebook, preview.cues), ensure_ascii=False)
    cursor = db.execute('INSERT INTO releases (preview_id, snapshot) VALUES (?, ?)',
                        (preview_id, snapshot))
    return Release(cursor.lastrowid, preview_id, preview.codebook, preview.cues)


def load_release(db, release_id: int) -> Release | None:
    row = db.execute('SELECT preview_id, snapshot FROM releases WHERE release_id = ?',
                     (release_id,)).fetchone()
    if row is None:
        return None
    codebook, cues = decode_plan(json.loads(row['snapshot']))
    return Release(release_id, row['preview_id'], codebook, cues)


def encode_release_snapshot(release: Release) -> dict:
    return {
        'release_id': release.release_id,
        'preview_id': release.preview_id,
        **encode_plan(release.codebook, release.cues),
    }


def decode_release_snapshot(snapshot: dict) -> Release:
    codebook, cues = decode_plan(snapshot)
    return Release(snapshot['release_id'], snapshot['preview_id'], codebook, cues)
