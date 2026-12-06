import json
from dataclasses import dataclass

from plates.layers import ColorLayer, layers_from_payload, normalize_layers
from plates.layout import PaperFrame
from plates.marks import PlateMark, marks_from_payload, validate_marks


@dataclass(frozen=True)
class Edition:
    edition_id: int
    frame: PaperFrame
    layers: tuple[ColorLayer, ...]
    marks: tuple[PlateMark, ...]

    def payload(self):
        return {'edition_id': self.edition_id, **layout_payload(self.frame, self.layers, self.marks)}


def parse_layout(data):
    return PaperFrame(data.get('size')), layers_from_payload(data.get('layers')), marks_from_payload(data.get('marks'))


def layout_payload(frame, layers, marks):
    return {
        'size': frame.size,
        'layers': {layer.code: [cell.pair() for cell in layer.cells] for layer in layers},
        'marks': [mark.payload() for mark in marks],
    }


def create_edition_tables(db):
    db.execute('''CREATE TABLE IF NOT EXISTS editions (
        id INTEGER PRIMARY KEY,
        sample_key TEXT UNIQUE,
        layout TEXT NOT NULL
    )''')


def _edition(row):
    return Edition(row[0], *parse_layout(json.loads(row[1])))


def get_edition(db, edition_id):
    row = db.execute('SELECT id, layout FROM editions WHERE id = ?', (edition_id,)).fetchone()
    if row is None:
        raise KeyError(f'未知冻结版 {edition_id}')
    return _edition(row)


def get_sample_edition(db, sample_key):
    row = db.execute('SELECT id, layout FROM editions WHERE sample_key = ?', (sample_key,)).fetchone()
    return None if row is None else _edition(row)


def freeze(db, frame, layers, marks, *, sample_key=None):
    layers = normalize_layers(frame, layers)
    marks = validate_marks(frame, marks)
    layout = json.dumps(layout_payload(frame, layers, marks), ensure_ascii=False)
    with db:
        cursor = db.execute('''INSERT INTO editions(sample_key, layout) VALUES (?, ?)
            ON CONFLICT(sample_key) DO NOTHING''', (sample_key, layout))
        if cursor.rowcount == 0:
            return get_sample_edition(db, sample_key)
        return Edition(cursor.lastrowid, frame, layers, marks)
