from itertools import chain

from plates.layers import colors_at
from press.impression import InkHit


def merge_ink_hits(*passes):
    hits = set(chain.from_iterable(passes))
    return tuple(sorted(hits, key=lambda hit: (hit.layer, hit.cell.y, hit.cell.x)))


def derive_ink_hits(edition, cell, selected_layers):
    edition.frame.require(cell, '实压纸格')
    colors = set(selected_layers).intersection(colors_at(edition.layers, cell))
    return merge_ink_hits(InkHit(cell, color) for color in colors)
