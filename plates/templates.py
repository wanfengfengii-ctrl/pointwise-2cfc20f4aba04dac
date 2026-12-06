import json
from dataclasses import dataclass

from plates.edition import layout_payload, parse_layout
from plates.layers import ColorLayer
from plates.layout import InvalidLayout, PaperFrame, validate_label
from plates.marks import PlateMark


@dataclass(frozen=True)
class LayoutTemplate:
    name: str
    frame: PaperFrame
    layers: tuple[ColorLayer, ...]
    marks: tuple[PlateMark, ...]

    def payload(self):
        return {'name': self.name, **layout_payload(self.frame, self.layers, self.marks)}


def create_template_tables(db):
    db.execute('''CREATE TABLE IF NOT EXISTS templates (
        name TEXT PRIMARY KEY,
        layout TEXT NOT NULL
    )''')


def get_template(db, name):
    validate_label(name, '工作版名')
    row = db.execute('SELECT layout FROM templates WHERE name = ?', (name,)).fetchone()
    if row is None:
        raise KeyError(f'未知工作版 {name}')
    return LayoutTemplate(name, *parse_layout(json.loads(row[0])))


def _save(db, name, frame, layers, marks, *, replace):
    validate_label(name, '工作版名')
    layers = tuple(layers)
    marks = tuple(marks)
    if len({layer.code for layer in layers}) != len(layers):
        raise InvalidLayout('草稿有重复色层编号')
    layout = json.dumps(layout_payload(frame, layers, marks), ensure_ascii=False)
    with db:
        if replace:
            db.execute('''INSERT INTO templates(name, layout) VALUES (?, ?)
                ON CONFLICT(name) DO UPDATE SET layout = excluded.layout''', (name, layout))
        else:
            db.execute('''INSERT INTO templates(name, layout) VALUES (?, ?)
                ON CONFLICT(name) DO NOTHING''', (name, layout))
        return get_template(db, name)


def save_template(db, name, frame, layers, marks):
    return _save(db, name, frame, layers, marks, replace=True)


def ensure_sample_template(db, name, frame, layers, marks):
    return _save(db, name, frame, layers, marks, replace=False)
