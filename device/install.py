import json
from dataclasses import asdict, dataclass

from codebook.model import CodebookDraft
from codebook.validation import validate_codebook
from device.storage import device_transaction
from program.model import Release
from program.planning import plan_cues
from program.releases import decode_release_snapshot, encode_release_snapshot


@dataclass(frozen=True)
class InstallationReceipt:
    installation_id: int
    show_id: str
    device_id: str
    release_id: int


@dataclass(frozen=True)
class InstalledShow:
    receipt: InstallationReceipt
    release: Release
    current_beat: int


class InstallationConflict(ValueError):
    pass


class UnknownInstallation(LookupError):
    pass


def load_installation(db, show_id: str) -> InstalledShow:
    row = db.execute('SELECT * FROM installations WHERE show_id = ?', (show_id,)).fetchone()
    if row is None:
        raise UnknownInstallation('show has not been installed on this device')
    receipt = InstallationReceipt(row['installation_id'], show_id, row['device_id'], row['release_id'])
    return InstalledShow(receipt, decode_release_snapshot(json.loads(row['snapshot'])), row['current_beat'])


def _validate_release(release: Release) -> None:
    identities = (release.release_id, release.preview_id, release.codebook.codebook_id)
    if any(type(value) is not int or not 1 <= value <= 2**63 - 1 for value in identities):
        raise ValueError('release, preview and codebook identities must be positive integers')
    validate_codebook(CodebookDraft(release.codebook.entries))
    for cue in release.cues:
        if any(type(value) is not int for value in (cue.slot_id, cue.start_beat, cue.end_beat)):
            raise ValueError('frozen slot and beats must be integers')
    rows = [{'cue_id': cue.cue_id, 'window': asdict(cue.window)} for cue in release.cues]
    if plan_cues(release.codebook, rows) != release.cues:
        raise ValueError('release beats or codes do not match its frozen program')


def install_release(db, show_id: str, device_id: str, release: Release) -> InstallationReceipt:
    _validate_release(release)
    with device_transaction(db):
        try:
            existing = load_installation(db, show_id)
        except UnknownInstallation:
            snapshot = json.dumps(encode_release_snapshot(release), ensure_ascii=False)
            cursor = db.execute('''
                INSERT INTO installations (show_id, device_id, release_id, snapshot)
                VALUES (?, ?, ?, ?)
            ''', (show_id, device_id, release.release_id, snapshot))
            return InstallationReceipt(cursor.lastrowid, show_id, device_id, release.release_id)
        if existing.receipt.device_id != device_id or existing.release != release:
            raise InstallationConflict('the show has a different installed release or device')
        return existing.receipt
