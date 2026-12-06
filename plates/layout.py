from dataclasses import dataclass


class InvalidLayout(ValueError):
    """The supplied paper, design or choice is invalid."""


@dataclass(frozen=True)
class Cell:
    x: int
    y: int

    def __post_init__(self):
        if type(self.x) is not int or type(self.y) is not int:
            raise InvalidLayout('格位须使用整数坐标')

    def pair(self):
        return [self.x, self.y]


def cell_from_pair(value):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise InvalidLayout('格位须是 [x,y]')
    return Cell(*value)


def row_column(cell):
    return cell.y, cell.x


def validate_label(value, field):
    if not isinstance(value, str) or not value or value != value.strip() or not value.isprintable():
        raise InvalidLayout(f'{field}须为非空且可显示的文字')
    return value


@dataclass(frozen=True)
class PaperFrame:
    size: int

    def __post_init__(self):
        if type(self.size) is not int or self.size < 1:
            raise InvalidLayout('纸框边长须为正整数')

    def contains(self, cell):
        return isinstance(cell, Cell) and 0 <= cell.x < self.size and 0 <= cell.y < self.size

    def require(self, cell, field):
        if not self.contains(cell):
            raise InvalidLayout(f'{field}超出纸框')
        return cell
