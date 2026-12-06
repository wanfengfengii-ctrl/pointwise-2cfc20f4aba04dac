from dataclasses import dataclass

from plates.layout import Cell, cell_from_pair, row_column


@dataclass(frozen=True)
class LayerDiscrepancy:
    layer: str
    missing: tuple[Cell, ...]
    extra: tuple[Cell, ...]

    def payload(self):
        return {
            'layer': self.layer,
            'missing': [cell.pair() for cell in self.missing],
            'extra': [cell.pair() for cell in self.extra],
        }

    @classmethod
    def from_payload(cls, data):
        return cls(data['layer'], tuple(map(cell_from_pair, data['missing'])),
                   tuple(map(cell_from_pair, data['extra'])))


def compare_layer(layer, expected, actual):
    expected = set(expected)
    actual = set(actual)
    return LayerDiscrepancy(layer, tuple(sorted(expected - actual, key=row_column)),
                            tuple(sorted(actual - expected, key=row_column)))
