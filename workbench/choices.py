from dataclasses import dataclass

from plates.layout import Cell, InvalidLayout


@dataclass(frozen=True)
class Choice:
    table_cell: Cell
    layer: str


def validate_choice(edition, choice):
    edition.frame.require(choice.table_cell, '台面试压格')
    if choice.layer not in {layer.code for layer in edition.layers}:
        raise InvalidLayout('所选色层不在本次冻结版内')
    return choice


@dataclass(frozen=True)
class PaperEffect:
    paper_cell: Cell
    layer: str
    inked: bool
