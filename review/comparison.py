from dataclasses import dataclass

from review.discrepancies import LayerDiscrepancy, compare_layer


@dataclass(frozen=True)
class ReviewReport:
    layers: tuple[LayerDiscrepancy, ...]

    @property
    def is_match(self):
        return all(not item.missing and not item.extra for item in self.layers)

    def payload(self):
        return {'is_match': self.is_match, 'layers': [layer.payload() for layer in self.layers]}

    @classmethod
    def from_payload(cls, data):
        return cls(tuple(LayerDiscrepancy.from_payload(layer) for layer in data['layers']))


def compare_impression(edition, impression):
    expected = {layer.code: layer.cells for layer in edition.layers}
    actual_layers = {hit.layer for hit in impression.ink_hits}
    layers = sorted(expected.keys() | actual_layers)
    return ReviewReport(tuple(compare_layer(layer, expected.get(layer, ()), impression.cells_for(layer))
                              for layer in layers))
