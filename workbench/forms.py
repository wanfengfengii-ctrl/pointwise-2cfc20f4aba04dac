import json
from dataclasses import dataclass
from html import escape
from urllib.parse import parse_qs

from plates.layout import Cell, InvalidLayout, cell_from_pair, validate_label
from workbench.choices import Choice, PaperEffect


@dataclass(frozen=True)
class ConfirmationForm:
    action_id: int
    fit_id: int
    choice: Choice


@dataclass(frozen=True)
class OfferedAction:
    form: ConfirmationForm
    effect: PaperEffect | None


def single_fields(query):
    fields = parse_qs(query, keep_blank_values=True, strict_parsing=True,
                      encoding='utf-8', errors='strict', max_num_fields=20)
    if any(len(values) != 1 for values in fields.values()):
        raise InvalidLayout('字段只可提交一次')
    return {name: values[0] for name, values in fields.items()}


def _parse_decimal(value, field):
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        return int(value)
    if type(value) is int:
        return value
    raise InvalidLayout(f'{field}须为整数')


def positive_identifier(value, field):
    number = _parse_decimal(value, field)
    if not 1 <= number <= 2**63 - 1:
        raise InvalidLayout(f'{field}须为有效正整数编号')
    return number


def parse_choice_form(fields):
    x = _parse_decimal(fields.get('x'), 'x')
    y = _parse_decimal(fields.get('y'), 'y')
    return Choice(Cell(x, y), validate_label(fields.get('layer'), '色层编号'))


def parse_confirmation_form(fields):
    return ConfirmationForm(positive_identifier(fields.get('action_id'), '动作号'),
                            positive_identifier(fields.get('fit_id'), '试装号'),
                            parse_choice_form(fields))


def render_confirmation_form(form, *, ready):
    fields = {
        'action_id': form.action_id, 'fit_id': form.fit_id,
        'x': form.choice.table_cell.x, 'y': form.choice.table_cell.y, 'layer': form.choice.layer,
    }
    inputs = ''.join(f'<input type="hidden" name="{name}" value="{escape(str(value))}">'
                     for name, value in fields.items())
    button = '确认试压' if ready else '刷新这项选择'
    return f'<form id="confirm" method="post" action="/confirm">{inputs}<button>{button}</button></form>'


def create_form_tables(db):
    db.execute('''CREATE TABLE IF NOT EXISTS offered_actions (
        id INTEGER PRIMARY KEY,
        fit_id INTEGER NOT NULL REFERENCES fits(id),
        choice TEXT NOT NULL,
        effect TEXT
    )''')


def issue_form(db, fit_id, choice, effect):
    choice_json = json.dumps([choice.table_cell.pair(), choice.layer], ensure_ascii=False)
    effect_json = None
    if effect is not None:
        effect_json = json.dumps([effect.paper_cell.pair(), effect.layer, effect.inked], ensure_ascii=False)
    cursor = db.execute('INSERT INTO offered_actions(fit_id, choice, effect) VALUES (?, ?, ?)',
                        (fit_id, choice_json, effect_json))
    return ConfirmationForm(cursor.lastrowid, fit_id, choice)


def get_offered_action(db, action_id):
    row = db.execute('SELECT fit_id, choice, effect FROM offered_actions WHERE id = ?', (action_id,)).fetchone()
    if row is None:
        raise KeyError(f'未知确认动作 {action_id}')
    cell, layer = json.loads(row[1])
    form = ConfirmationForm(action_id, row[0], Choice(cell_from_pair(cell), layer))
    effect = None
    if row[2] is not None:
        paper_cell, effect_layer, inked = json.loads(row[2])
        effect = PaperEffect(cell_from_pair(paper_cell), effect_layer, inked)
    return OfferedAction(form, effect)
