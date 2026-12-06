from dataclasses import dataclass, replace
from html import escape

from fitting.placement import table_to_paper
from fitting.session import get_fit_record
from plates.edition import Edition, get_edition
from plates.layers import colors_at
from plates.layout import Cell
from workbench.choices import Choice, PaperEffect, validate_choice
from workbench.forms import ConfirmationForm, issue_form, render_confirmation_form


@dataclass(frozen=True)
class Preview:
    fit_id: int
    edition: Edition
    choice: Choice
    state: str
    effect: PaperEffect | None
    form: ConfirmationForm | None = None


def evaluate_preview(db, fit_id, choice=None):
    fit = get_fit_record(db, fit_id)
    edition = get_edition(db, fit.edition_id)
    if choice is None:
        choice = Choice(Cell(0, 0), edition.layers[0].code)
    validate_choice(edition, choice)
    if fit.location.state == 'conflict':
        return Preview(fit_id, edition, choice, 'conflict', None)
    effects = set()
    for orientation in fit.location.candidates:
        cell = table_to_paper(edition.frame, choice.table_cell, orientation)
        effects.add(PaperEffect(cell, choice.layer, choice.layer in colors_at(edition.layers, cell)))
    if len(effects) == 1:
        return Preview(fit_id, edition, choice, 'ready', effects.pop())
    return Preview(fit_id, edition, choice, 'pending', None)


def offer_preview(db, current):
    form = issue_form(db, current.fit_id, current.choice, current.effect)
    return replace(current, form=form)


def preview(db, fit_id, choice=None):
    with db:
        db.execute('BEGIN IMMEDIATE')
        return offer_preview(db, evaluate_preview(db, fit_id, choice))


def page(title, content):
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{escape(title)}</title>
<style>
body {{ font: 1rem/1.55 system-ui, sans-serif; max-width: 47rem; padding: 1.5rem; margin: auto; color: #222822; background: #faf8f1; }}
a {{ color: #244f45; }} fieldset {{ border: 1px solid #acac9c; margin: 1rem 0; padding: 1rem; }}
label {{ display: inline-block; margin: 0 1rem .5rem 0; }} button, input, select {{ font: inherit; }}
button {{ padding: .3rem .8rem; }} input[type=number] {{ width: 5rem; }}
</style></head><body><nav><a href="/">试装列表</a></nav>{content}</body></html>'''


def _selection_form(current):
    choice = current.choice
    options = []
    for layer in current.edition.layers:
        selected = ' selected' if layer.code == choice.layer else ''
        code = escape(layer.code)
        options.append(f'<option value="{code}"{selected}>{code}</option>')
    last = current.edition.frame.size - 1
    return f'''<form id="selection" method="get" action="/workbench"><fieldset><legend>台面试压选择</legend>
<input type="hidden" name="fit_id" value="{current.fit_id}">
<label>列 x <input type="number" name="x" min="0" max="{last}" value="{choice.table_cell.x}" required></label>
<label>行 y <input type="number" name="y" min="0" max="{last}" value="{choice.table_cell.y}" required></label>
<label>色层 <select name="layer">{''.join(options)}</select></label><button>看样</button>
</fieldset></form>'''


def render_preview(current, *, review_required=False, inquiry=False, panel=''):
    state = 'inquiry' if inquiry else ('review' if review_required and current.effect is not None else current.state)
    if state == 'conflict':
        explanation = '<p>定位矛盾。当前实读无法同时成立。</p>'
    elif state == 'inquiry':
        effect = current.effect
        cell = effect.paper_cell
        ink = '着色' if effect.inked else '该层此格无墨'
        explanation = (f'<p>压台失答，结果待查。已保留原选，可凭同号同参表单重开续办。</p>'
                       f'<p id="paper-effect">纸面 ({cell.x}, {cell.y}) · {escape(effect.layer)} · {ink}</p>')
    elif current.effect is None:
        explanation = '<p>待定位。当前实读还不能确定该选择的纸面效果。</p>'
    else:
        effect = current.effect
        cell = effect.paper_cell
        ink = '着色' if effect.inked else '该层此格无墨'
        prompt = '<p>请查看新的纸面效果并重新确认。</p>' if review_required else ''
        explanation = f'{prompt}<p id="paper-effect">纸面 ({cell.x}, {cell.y}) · {escape(effect.layer)} · {ink}</p>'
    button = render_confirmation_form(current.form, ready=current.effect is not None) if current.form else ''
    return page('套色试压', f'''<main data-state="{state}"><h1>套色试压</h1>
<p>试装 {current.fit_id} · 冻结版 {current.edition.edition_id}</p>{_selection_form(current)}
{explanation}{button}</main>{panel}''')
