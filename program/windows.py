from program.model import CueWindow


class InvalidCueWindow(ValueError):
    pass


def earliest_cue_span(window: CueWindow, previous_end: int, length: int) -> tuple[int, int]:
    if type(window.start) is not int or type(window.end) is not int:
        raise InvalidCueWindow('window endpoints must be integers')
    if length <= 0:
        raise InvalidCueWindow('a cue needs at least one beat')
    start = max(1, window.start, previous_end + 1)
    end = start + length - 1
    if end > window.end:
        raise InvalidCueWindow('the whole code does not fit in the window')
    return start, end
