import json
from dataclasses import asdict

from codebook.catalog import load_codebook
from codebook.model import CodeEntry, FrozenCodebook
from program.model import CueWindow, Preview, ProgramCue, ScheduledCue
from program.windows import InvalidCueWindow, earliest_cue_span


class UnplaceableCue(ValueError):
    def __init__(self, position, cue_id, message):
        super().__init__(message)
        self.position = position
        self.cue_id = cue_id


class UnknownCodebook(ValueError):
    pass


def initialize_previews(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS previews (
            preview_id INTEGER PRIMARY KEY,
            codebook_id INTEGER NOT NULL REFERENCES codebooks(codebook_id),
            snapshot TEXT NOT NULL
        )
    ''')


def plan_cues(codebook: FrozenCodebook, rows) -> tuple[ScheduledCue, ...]:
    if not isinstance(rows, list) or not rows:
        raise UnplaceableCue(1, None, 'at least one program cue is required')
    planned = []
    previous_end = 0
    for position, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise UnplaceableCue(position, None, 'expected a program cue object')
        cue_id = row.get('cue_id')
        if not isinstance(cue_id, str) or codebook.code_for(cue_id) is None:
            name = cue_id if isinstance(cue_id, str) else None
            if name is not None:
                name = name.encode('utf-8', errors='replace').decode('utf-8')
            raise UnplaceableCue(position, name, 'cue is absent from the frozen codebook')
        code = codebook.code_for(cue_id)
        window = row.get('window')
        if not isinstance(window, dict):
            raise UnplaceableCue(position, cue_id, 'expected a cue window object')
        program_cue = ProgramCue(cue_id, CueWindow(window.get('start'), window.get('end')))
        try:
            start, end = earliest_cue_span(program_cue.window, previous_end, len(code))
        except InvalidCueWindow as error:
            raise UnplaceableCue(position, cue_id, str(error)) from error
        planned.append(ScheduledCue(position, program_cue.cue_id, code,
                                    program_cue.window, start, end))
        previous_end = end
    return tuple(planned)


def encode_plan(codebook, cues):
    return {
        'codebook_id': codebook.codebook_id,
        'entries': [asdict(entry) for entry in codebook.entries],
        'cues': [asdict(cue) | {'length': cue.length} for cue in cues],
    }


def decode_plan(snapshot):
    entries = tuple(CodeEntry(**value) for value in snapshot['entries'])
    codebook = FrozenCodebook(snapshot['codebook_id'], entries)
    cues = tuple(
        ScheduledCue(value['slot_id'], value['cue_id'], value['code'],
                     CueWindow(**value['window']), value['start_beat'], value['end_beat'])
        for value in snapshot['cues']
    )
    return codebook, cues


def create_preview(db, codebook_id: int, rows) -> Preview:
    codebook = load_codebook(db, codebook_id)
    if codebook is None:
        raise UnknownCodebook('unknown codebook')
    cues = plan_cues(codebook, rows)
    snapshot = json.dumps(encode_plan(codebook, cues), ensure_ascii=False)
    cursor = db.execute('INSERT INTO previews (codebook_id, snapshot) VALUES (?, ?)',
                        (codebook_id, snapshot))
    return Preview(cursor.lastrowid, codebook, cues)


def load_preview(db, preview_id: int) -> Preview | None:
    row = db.execute('SELECT snapshot FROM previews WHERE preview_id = ?', (preview_id,)).fetchone()
    if row is None:
        return None
    codebook, cues = decode_plan(json.loads(row['snapshot']))
    return Preview(preview_id, codebook, cues)
