from enum import StrEnum

from plates.layout import Cell, InvalidLayout


class Orientation(StrEnum):
    UPRIGHT = 'upright'
    HALF_TURN = 'half-turn'


def table_to_paper(frame, cell, orientation):
    frame.require(cell, '台面格位')
    if orientation is Orientation.UPRIGHT:
        return cell
    if orientation is Orientation.HALF_TURN:
        last = frame.size - 1
        return Cell(last - cell.x, last - cell.y)
    raise InvalidLayout('未知纸框放向')
