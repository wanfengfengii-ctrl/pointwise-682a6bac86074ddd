from codebook.model import CodebookDraft, VIBRATION_SYMBOLS


class InvalidCodebook(ValueError):
    def __init__(self, message, cue_id=None):
        super().__init__(message)
        self.cue_id = cue_id


def validate_codebook(draft: CodebookDraft) -> None:
    if not draft.entries:
        raise InvalidCodebook('at least one cue is required')

    by_code = {}
    cue_ids = set()
    for entry in draft.entries:
        cue_id, code = entry.cue_id, entry.code
        if not isinstance(cue_id, str) or not cue_id.strip():
            raise InvalidCodebook('cue_id must be a nonempty string')
        try:
            cue_id.encode('utf-8')
        except UnicodeError as error:
            raise InvalidCodebook('cue_id must be valid Unicode') from error
        if cue_id in cue_ids:
            raise InvalidCodebook('duplicate cue_id', cue_id)
        if not isinstance(code, str) or not code or set(code) - VIBRATION_SYMBOLS:
            raise InvalidCodebook('code must be a nonempty string of S and L', cue_id)
        if code in by_code:
            raise InvalidCodebook(f'duplicate code with {by_code[code]}', cue_id)
        cue_ids.add(cue_id)
        by_code[code] = cue_id

    ordered = sorted(by_code)
    # In lexicographic order all extensions of one code are contiguous.
    for shorter, following in zip(ordered, ordered[1:]):
        if following.startswith(shorter):
            raise InvalidCodebook(
                f'code extends the code for {by_code[shorter]}', by_code[following]
            )
