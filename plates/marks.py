from dataclasses import dataclass

from plates.layout import Cell, InvalidLayout, cell_from_pair, row_column, validate_label


@dataclass(frozen=True)
class PlateMark:
    cell: Cell
    code: str

    def __post_init__(self):
        validate_label(self.code, '标记识别值')

    def payload(self):
        return {'cell': self.cell.pair(), 'code': self.code}


def marks_from_payload(items):
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise InvalidLayout('marks 须为标记对象列表')
    return tuple(PlateMark(cell_from_pair(item.get('cell')), item.get('code')) for item in items)


def validate_marks(frame, marks):
    by_cell = {}
    for mark in marks:
        if not isinstance(mark, PlateMark):
            raise InvalidLayout('未知纸面标记')
        frame.require(mark.cell, '纸面标记')
        previous = by_cell.get(mark.cell)
        if previous is not None and previous.code != mark.code:
            raise InvalidLayout('同一纸格须有一致的标记识别值')
        by_cell[mark.cell] = mark
    if not by_cell:
        raise InvalidLayout('冻结校样须有定位标记')
    return tuple(by_cell[cell] for cell in sorted(by_cell, key=row_column))
