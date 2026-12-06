from dataclasses import dataclass

from fitting.placement import Orientation
from plates.layout import Cell, InvalidLayout, cell_from_pair, validate_label


@dataclass(frozen=True)
class MarkReading:
    cell: Cell
    code: str

    def payload(self):
        return {'kind': 'mark', 'cell': self.cell.pair(), 'code': self.code}


@dataclass(frozen=True)
class BackMarkReading:
    orientation: Orientation

    def payload(self):
        return {'kind': 'back', 'orientation': self.orientation.value}


def validate_reading(frame, reading):
    if isinstance(reading, MarkReading):
        frame.require(reading.cell, '台面标记')
        validate_label(reading.code, '实读识别值')
    elif not isinstance(reading, BackMarkReading) or not isinstance(reading.orientation, Orientation):
        raise InvalidLayout('未知标记读数或背标')
    return reading


def reading_from_payload(data):
    kind = data.get('kind')
    if kind == 'mark':
        return MarkReading(cell_from_pair(data.get('cell')), data.get('code'))
    if kind == 'back':
        try:
            return BackMarkReading(Orientation(data.get('orientation')))
        except (TypeError, ValueError) as error:
            raise InvalidLayout('未知背标放向') from error
    raise InvalidLayout('未知读数类型')
