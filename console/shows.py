import json
from dataclasses import dataclass
from uuid import uuid4

from program.releases import load_release


@dataclass(frozen=True)
class Show:
    show_id: str
    release_id: int
    device_id: str
    installation: dict | None

    @property
    def status(self) -> str:
        return 'installed' if self.installation is not None else 'pending_install'


class UnknownShow(LookupError):
    pass


class UnknownRelease(LookupError):
    pass


class ShowConflict(ValueError):
    pass


def initialize_shows(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS shows (
            show_id TEXT PRIMARY KEY NOT NULL,
            release_id INTEGER NOT NULL REFERENCES releases(release_id),
            device_id TEXT NOT NULL,
            installation TEXT
        )
    ''')


def load_show(db, show_id: str) -> Show:
    row = db.execute('SELECT * FROM shows WHERE show_id = ?', (show_id,)).fetchone()
    if row is None:
        raise UnknownShow('unknown show')
    proof = json.loads(row['installation']) if row['installation'] is not None else None
    return Show(show_id, row['release_id'], row['device_id'], proof)


def open_show(db, show_id: str | None, release_id: int, device_id: str) -> Show:
    show_id = show_id if show_id is not None else f'show-{uuid4().hex}'
    try:
        existing = load_show(db, show_id)
    except UnknownShow:
        if load_release(db, release_id) is None:
            raise UnknownRelease('unknown release')
        db.execute('INSERT INTO shows (show_id, release_id, device_id) VALUES (?, ?, ?)',
                   (show_id, release_id, device_id))
        return Show(show_id, release_id, device_id, None)
    if (existing.release_id, existing.device_id) != (release_id, device_id):
        raise ShowConflict('show_id is already bound to other parameters')
    return existing


def confirm_installation(db, show_id: str, proof: dict | None) -> Show:
    show = load_show(db, show_id)
    if show.installation is not None or proof is None:
        return show
    bound = {'show_id': show_id, 'release_id': show.release_id, 'device_id': show.device_id}
    installation_id = proof.get('installation_id')
    if (type(installation_id) is not int or installation_id <= 0
            or type(proof.get('release_id')) is not int
            or any(proof.get(key) != value for key, value in bound.items())):
        return show
    bound['installation_id'] = installation_id
    db.execute('UPDATE shows SET installation = ? WHERE show_id = ? AND installation IS NULL',
               (json.dumps(bound, ensure_ascii=False), show_id))
    return load_show(db, show_id)
