from dataclasses import dataclass

from plates.layout import Cell, InvalidLayout, cell_from_pair, row_column, validate_label


@dataclass(frozen=True)
class ColorLayer:
    code: str
    cells: tuple[Cell, ...]

    def __post_init__(self):
        validate_label(self.code, '色层编号')


def layers_from_payload(items):
    if not isinstance(items, dict) or any(not isinstance(cells, list) for cells in items.values()):
        raise InvalidLayout('layers 须为色层编号到格位列表的映射')
    return tuple(ColorLayer(code, tuple(cell_from_pair(cell) for cell in cells)) for code, cells in items.items())


def normalize_layers(frame, layers):
    by_code = {}
    for layer in layers:
        if not isinstance(layer, ColorLayer) or layer.code in by_code:
            raise InvalidLayout('色层编号须各自独立')
        cells = {frame.require(cell, f'{layer.code} 色层格位') for cell in layer.cells}
        by_code[layer.code] = ColorLayer(layer.code, tuple(sorted(cells, key=row_column)))
    if len(by_code) != 2:
        raise InvalidLayout('冻结校样须有两个色层')
    return tuple(by_code[code] for code in sorted(by_code))


def colors_at(layers, cell):
    return tuple(sorted(layer.code for layer in layers if cell in layer.cells))
