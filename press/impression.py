from dataclasses import dataclass

from plates.layout import Cell


@dataclass(frozen=True)
class InkHit:
    cell: Cell
    layer: str

    def payload(self):
        return {'cell': self.cell.pair(), 'layer': self.layer}


@dataclass(frozen=True)
class Impression:
    press_id: int
    fit_id: int
    edition_id: int
    table_cell: Cell
    paper_cell: Cell
    layer: str
    ink_hits: tuple[InkHit, ...]

    def cells_for(self, layer):
        return frozenset(hit.cell for hit in self.ink_hits if hit.layer == layer)

    def payload(self):
        return {
            'press_id': self.press_id,
            'fit_id': self.fit_id,
            'edition_id': self.edition_id,
            'table_cell': self.table_cell.pair(),
            'paper_cell': self.paper_cell.pair(),
            'layer': self.layer,
            'ink_hits': [hit.payload() for hit in self.ink_hits],
        }
