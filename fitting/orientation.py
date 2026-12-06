from dataclasses import dataclass

from fitting.observations import BackMarkReading
from fitting.placement import Orientation, table_to_paper


@dataclass(frozen=True)
class LocationStatus:
    state: str
    candidates: tuple[Orientation, ...]


def matches_readings(edition, readings, orientation):
    marks = {mark.cell: mark.code for mark in edition.marks}
    for reading in readings:
        if isinstance(reading, BackMarkReading):
            if reading.orientation is not orientation:
                return False
        else:
            paper_cell = table_to_paper(edition.frame, reading.cell, orientation)
            if marks.get(paper_cell) != reading.code:
                return False
    return True


def locate(edition, readings):
    readings = tuple(readings)
    if not readings:
        return LocationStatus('waiting', ())
    candidates = tuple(option for option in Orientation if matches_readings(edition, readings, option))
    if not candidates:
        return LocationStatus('conflict', ())
    state = 'unique' if len(candidates) == 1 else 'ambiguous'
    return LocationStatus(state, candidates)
