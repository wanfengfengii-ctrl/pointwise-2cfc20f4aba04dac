import json
from dataclasses import dataclass

from fitting.placement import Orientation
from fitting.session import get_fit_record
from plates.edition import get_edition
from plates.layout import Cell, cell_from_pair
from press.impression import Impression, InkHit
from press.ledger import find_accepted_action, record_strike
from press.overprint import derive_ink_hits, merge_ink_hits
from press.receipt import Receipt, get_receipt
from press.rig import PressUnavailable, StaleChannel
from press.strike import StrikeConflict
from review.comparison import compare_impression
from workbench.choices import Choice
from workbench.forms import get_offered_action
from workbench.view import Preview, evaluate_preview, offer_preview, preview


@dataclass(frozen=True)
class PressPaper:
    paper_id: int
    fit_id: int
    edition_id: int
    orientation: Orientation
    channel: int
    sealed: bool


@dataclass(frozen=True)
class PaperConfirmation:
    state: str
    receipt: Receipt | None = None
    preview: object | None = None


@dataclass(frozen=True)
class PaperReviewResult:
    state: str
    payload: dict | None = None


def create_paper_tables(db):
    db.execute('''CREATE TABLE IF NOT EXISTS press_papers (
        id INTEGER PRIMARY KEY,
        fit_id INTEGER NOT NULL UNIQUE REFERENCES fits(id),
        edition_id INTEGER NOT NULL REFERENCES editions(id),
        orientation TEXT NOT NULL,
        channel INTEGER NOT NULL,
        sealed INTEGER NOT NULL DEFAULT 0
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS press_paper_actions (
        action_id INTEGER PRIMARY KEY REFERENCES offered_actions(id),
        paper_id INTEGER NOT NULL REFERENCES press_papers(id),
        fit_id INTEGER NOT NULL REFERENCES fits(id),
        channel INTEGER NOT NULL,
        state TEXT NOT NULL,
        table_cell TEXT NOT NULL,
        paper_cell TEXT NOT NULL,
        layer TEXT NOT NULL,
        mark TEXT NOT NULL,
        evidence TEXT,
        accepted_seq INTEGER UNIQUE
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS paper_actions_for_paper ON press_paper_actions(paper_id, accepted_seq)')
    db.execute('''CREATE TABLE IF NOT EXISTS paper_signoffs (
        id INTEGER PRIMARY KEY,
        paper_id INTEGER NOT NULL UNIQUE REFERENCES press_papers(id),
        fit_id INTEGER NOT NULL REFERENCES fits(id),
        edition_id INTEGER NOT NULL REFERENCES editions(id),
        orientation TEXT NOT NULL,
        payload TEXT NOT NULL
    )''')


def _row_to_paper(row):
    return PressPaper(row[0], row[1], row[2], Orientation(row[3]), row[4], bool(row[5]))


def get_paper_for_fit(db, fit_id):
    row = db.execute('''SELECT id, fit_id, edition_id, orientation, channel, sealed
        FROM press_papers WHERE fit_id = ?''', (fit_id,)).fetchone()
    return None if row is None else _row_to_paper(row)


def get_paper(db, paper_id):
    row = db.execute('''SELECT id, fit_id, edition_id, orientation, channel, sealed
        FROM press_papers WHERE id = ?''', (paper_id,)).fetchone()
    return None if row is None else _row_to_paper(row)


def ensure_paper_for_fit(db, fit_id):
    paper = get_paper_for_fit(db, fit_id)
    if paper is None:
        raise KeyError('该试装未登记外接压台纸')
    return paper


def mark_for_action(action_id):
    return f'A{action_id}'


def register_paper(db, fit_id, rig):
    with db:
        db.execute('BEGIN IMMEDIATE')
        fit = get_fit_record(db, fit_id)
        if get_paper_for_fit(db, fit_id) is not None:
            raise StrikeConflict('该试装已登记外接压台纸')
        if db.execute('SELECT 1 FROM press_papers').fetchone() is not None:
            raise StrikeConflict('外接压台纸已登记，全程只办理这一台和这一张纸')
        if fit.location.state != 'unique':
            raise StrikeConflict('只受理已唯一定向的试装纸')
        if db.execute('SELECT 1 FROM impressions WHERE fit_id = ?', (fit_id,)).fetchone() is not None:
            raise StrikeConflict('已有正式压印的试装不能登记外接压台纸')
        orientation = fit.location.candidates[0]
        try:
            channel = rig.read().channel
        except PressUnavailable:
            channel = 1
        cursor = db.execute('''INSERT INTO press_papers(fit_id, edition_id, orientation, channel, sealed)
            VALUES (?, ?, ?, ?, 0)''', (fit_id, fit.edition_id, orientation.value, channel))
        return get_paper(db, cursor.lastrowid)


def _load_action(db, action_id):
    return db.execute('''SELECT action_id, paper_id, fit_id, channel, state, table_cell, paper_cell,
        layer, mark, evidence, accepted_seq FROM press_paper_actions WHERE action_id = ?''',
                      (action_id,)).fetchone()


def _evidence_text(reading, mark):
    return (f'通道 {reading.channel} · 总计数 {reading.counter} · '
            f'边条痕 {sorted(reading.marks)} · 本号标记 {mark}')


def _accept(db, row, reading):
    action_id, paper_id, fit_id, _, _, table_cell, paper_cell, layer, mark, _, _ = row
    fit = get_fit_record(db, fit_id)
    edition = get_edition(db, fit.edition_id)
    sequence = db.execute('SELECT coalesce(max(accepted_seq), 0) + 1 FROM press_paper_actions WHERE paper_id = ?',
                          (paper_id,)).fetchone()[0]
    paper_cell_obj = cell_from_pair(json.loads(paper_cell))
    hits = derive_ink_hits(edition, paper_cell_obj, (layer,))
    impression = Impression(action_id, fit_id, fit.edition_id, cell_from_pair(json.loads(table_cell)),
                            paper_cell_obj, layer, hits)
    record_strike(db, impression)
    evidence = _evidence_text(reading, mark)
    db.execute('''UPDATE press_paper_actions SET state = 'accepted', evidence = ?, accepted_seq = ?
        WHERE action_id = ?''', (evidence, sequence, action_id))
    return Receipt(impression), evidence


def _attempt_pulse(db, rig, row, *, max_refresh=2):
    """Drive the rig for a queued action. Returns ('accepted', reading) or ('uncertain', None)."""
    action_id, _, _, channel, _, table_cell, _, layer, mark, _, _ = row
    table = cell_from_pair(json.loads(table_cell))
    refreshed = 0
    while True:
        try:
            return 'accepted', rig.pulse(channel, table.x, table.y, layer, mark=mark)
        except PressUnavailable:
            return 'uncertain', None
        except StaleChannel:
            refreshed += 1
            if refreshed > max_refresh:
                raise StrikeConflict('压台指令通道已失效且无法续办')
            reading = rig.read()
            if mark in reading.marks:
                return 'accepted', reading
            paper = get_paper(db, row[1])
            channel = paper.channel
            db.execute('UPDATE press_paper_actions SET channel = ? WHERE action_id = ?', (channel, action_id))
            row = _load_action(db, action_id)


def _reconcile_pending(db, rig, row):
    """Reopen handling: the original pulse went unanswered and the link is back."""
    action_id, paper_id, _, channel, _, _, _, _, mark, _, _ = row
    reading = rig.read()
    if mark in reading.marks:
        receipt, _ = _accept(db, row, reading)
        return 'accepted', receipt
    # The unanswered pulse may still land late: prove the old channel can never
    # strike again before issuing any replacement on the new live channel.
    live = rig.isolate(channel)
    if live != channel:
        db.execute('UPDATE press_papers SET channel = ? WHERE id = ?', (live, paper_id))
        db.execute('UPDATE press_paper_actions SET channel = ? WHERE action_id = ?', (live, action_id))
        row = _load_action(db, action_id)
        reading = rig.read()
        if mark in reading.marks:
            receipt, _ = _accept(db, row, reading)
            return 'accepted', receipt
    outcome, reading = _attempt_pulse(db, rig, row)
    if outcome == 'accepted':
        receipt, _ = _accept(db, row, reading)
        return 'accepted', receipt
    return 'uncertain', None


def _inquiry_preview(db, form):
    current = evaluate_preview(db, form.fit_id, form.choice)
    return Preview(current.fit_id, current.edition, current.choice, 'inquiry',
                   current.effect, get_offered_action(db, form.action_id).form)


def confirm_paper(db, form, rig):
    with db:
        db.execute('BEGIN IMMEDIATE')
        paper = ensure_paper_for_fit(db, form.fit_id)
        accepted = find_accepted_action(db, form.action_id)
        if accepted is not None:
            if not accepted.matches(form.fit_id, form.choice.table_cell, form.choice.layer):
                raise StrikeConflict('已办动作号的原参数不同')
            return PaperConfirmation('accepted', receipt=Receipt(accepted.impression))
        if paper.sealed:
            raise StrikeConflict('纸已签存封纸，不能再次试压')
        row = _load_action(db, form.action_id)
        pending = db.execute('''SELECT action_id FROM press_paper_actions
            WHERE paper_id = ? AND state = 'pending' ''', (paper.paper_id,)).fetchone()
        if row is None:
            if pending is not None:
                raise StrikeConflict('有待查指令未结，不能另起试压')
            offered = get_offered_action(db, form.action_id)
            if offered.form != form:
                raise StrikeConflict('确认参数与原工作页不一致')
            current = evaluate_preview(db, form.fit_id, form.choice)
            if current.effect is None:
                return PaperConfirmation(current.state, preview=offer_preview(db, current))
            if current.effect != offered.effect:
                return PaperConfirmation('review', preview=offer_preview(db, current))
            mark = mark_for_action(form.action_id)
            db.execute('''INSERT INTO press_paper_actions
                (action_id, paper_id, fit_id, channel, state, table_cell, paper_cell, layer, mark)
                VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?)''', (
                form.action_id, paper.paper_id, form.fit_id, paper.channel,
                json.dumps(form.choice.table_cell.pair()),
                json.dumps(current.effect.paper_cell.pair()), form.choice.layer, mark))
            row = _load_action(db, form.action_id)
            # First dispatch: a lost answer means the stroke may or may not have
            # happened, so the result is uncertain and no reconciliation is attempted.
            outcome, reading = _attempt_pulse(db, rig, row)
            if outcome == 'uncertain':
                return PaperConfirmation('inquiry', preview=_inquiry_preview(db, form))
            receipt, _ = _accept(db, row, reading)
            return PaperConfirmation('accepted', receipt=receipt)
        if (row[2], cell_from_pair(json.loads(row[5])), row[7]) != (
                form.fit_id, form.choice.table_cell, form.choice.layer):
            raise StrikeConflict('同号改参不能续办')
        if row[4] != 'pending':
            raise StrikeConflict('该确认号当前状态不能续办')
        if pending is not None and pending[0] != form.action_id:
            raise StrikeConflict('有待查指令未结，不能另起试压')
        # Reopen with the same action number and parameters. The link must answer
        # first; if it is still down the instruction stays pending for another retry.
        try:
            outcome, receipt = _reconcile_pending(db, rig, row)
        except PressUnavailable:
            return PaperConfirmation('inquiry', preview=_inquiry_preview(db, form))
        if outcome == 'accepted':
            return PaperConfirmation('accepted', receipt=receipt)
        return PaperConfirmation('inquiry', preview=_inquiry_preview(db, form))


def _paper_ink_hits(db, paper_id):
    rows = db.execute('''SELECT i.ink_hits FROM impressions i
        JOIN press_paper_actions a ON a.action_id = i.press_id
        WHERE a.paper_id = ? AND a.state = 'accepted' ''', (paper_id,)).fetchall()
    collected = set()
    for (payload,) in rows:
        for hit in json.loads(payload):
            collected.add(InkHit(cell_from_pair(hit['cell']), hit['layer']))
    return merge_ink_hits(tuple(collected))


def _paper_report(db, paper, edition):
    ink_hits = _paper_ink_hits(db, paper.paper_id)
    whole = Impression(0, paper.fit_id, paper.edition_id, None, None, '', ink_hits)
    return compare_impression(edition, whole)


def review_paper(db, fit_id):
    with db:
        db.execute('BEGIN IMMEDIATE')
        paper = ensure_paper_for_fit(db, fit_id)
        if db.execute('SELECT 1 FROM paper_signoffs WHERE paper_id = ?', (paper.paper_id,)).fetchone() is not None:
            raise StrikeConflict('该纸已签存，不能重复签存')
        if db.execute('''SELECT 1 FROM press_paper_actions
                WHERE paper_id = ? AND state = 'pending' ''', (paper.paper_id,)).fetchone() is not None:
            return PaperReviewResult('pending')
        accepted = db.execute('''SELECT action_id, table_cell, paper_cell, layer, evidence
            FROM press_paper_actions WHERE paper_id = ? AND state = 'accepted' ORDER BY accepted_seq''',
                              (paper.paper_id,)).fetchall()
        if not accepted:
            raise StrikeConflict('纸上没有正式实压，不能签存')
        edition = get_edition(db, paper.edition_id)
        report = _paper_report(db, paper, edition)
        actions = [{'action_id': action_id, 'paper_cell': json.loads(paper_cell),
                    'layer': layer, 'evidence': evidence}
                   for action_id, _table_cell, paper_cell, layer, evidence in accepted]
        payload = {
            'signoff_id': None,
            'fit_id': paper.fit_id,
            'edition_id': paper.edition_id,
            'orientation': paper.orientation.value,
            'actions': actions,
            'report': report.payload(),
        }
        cursor = db.execute('''INSERT INTO paper_signoffs(paper_id, fit_id, edition_id, orientation, payload)
            VALUES (?, ?, ?, ?, ?)''',
                            (paper.paper_id, paper.fit_id, paper.edition_id, paper.orientation.value,
                             json.dumps(payload, ensure_ascii=False)))
        payload['signoff_id'] = cursor.lastrowid
        db.execute('UPDATE paper_signoffs SET payload = ? WHERE id = ?',
                   (json.dumps(payload, ensure_ascii=False), cursor.lastrowid))
        db.execute('UPDATE press_papers SET sealed = 1 WHERE id = ?', (paper.paper_id,))
        return PaperReviewResult('signed', payload)


def get_paper_signoff(db, signoff_id):
    row = db.execute('SELECT payload FROM paper_signoffs WHERE id = ?', (signoff_id,)).fetchone()
    if row is None:
        return None
    return json.loads(row[0])


def guard_legacy_review(db, fit_id):
    if get_paper_for_fit(db, fit_id) is not None:
        raise StrikeConflict('登记后的外接压台纸拒绝单笔核收')


def edition_fit_id(db, edition_id):
    row = db.execute('SELECT id FROM fits WHERE edition_id = ? ORDER BY id LIMIT 1', (edition_id,)).fetchone()
    return None if row is None else row[0]


def paper_panel(db, fit_id):
    paper = get_paper_for_fit(db, fit_id)
    if paper is None:
        return f'''<section id="press-paper"><h2>外接压台纸</h2>
<form method="post" action="/fits/{fit_id}/press-paper"><button>登记外接压台纸</button></form></section>'''
    pending = db.execute('SELECT count(*) FROM press_paper_actions WHERE paper_id = ? AND state = ?',
                         (paper.paper_id, 'pending')).fetchone()[0]
    accepted = db.execute('SELECT count(*) FROM press_paper_actions WHERE paper_id = ? AND state = ?',
                          (paper.paper_id, 'accepted')).fetchone()[0]
    status = '已签存封纸' if paper.sealed else (f'待查 {pending} 笔' if pending else f'已实压 {accepted} 笔')
    review_form = '' if paper.sealed else f'''
<form method="post" action="/fits/{paper.fit_id}/paper-review"><button>整纸核收签存</button></form>'''
    link = ''
    signoff = db.execute('SELECT id FROM paper_signoffs WHERE paper_id = ?', (paper.paper_id,)).fetchone()
    if signoff is not None:
        link = f'<p><a href="/paper-reviews/{signoff[0]}">查阅签件 {signoff[0]}</a></p>'
    return f'''<section id="press-paper" data-sealed="{int(paper.sealed)}"><h2>外接压台纸</h2>
<p>放向 {paper.orientation.value} · {status}</p>{review_form}{link}</section>'''


def _paper_demo_confirm(db, rig, fit_id, table_cell, layer):
    current = preview(db, fit_id, Choice(table_cell, layer))
    return confirm_paper(db, current.form, rig)


def run_paper_demo(db, rig, controls, fit_id):
    """Exercise the external-paper drill: red pass, then a lost blue pass and reopen."""
    paper = register_paper(db, fit_id, rig)
    red = _paper_demo_confirm(db, rig, fit_id, Cell(0, 0), 'red')
    if red.receipt is None:
        raise RuntimeError('外接纸红层首压未受理')
    controls.fault_next('after')
    blue = _paper_demo_confirm(db, rig, fit_id, Cell(2, 0), 'blue')
    if blue.state != 'inquiry':
        raise RuntimeError('蓝层失答应返回待查')
    pending_form = blue.preview.form
    if get_receipt_safe(db, pending_form.action_id) is not None:
        raise RuntimeError('待查动作不应已有正式回执')
    if review_paper(db, fit_id).state != 'pending':
        raise RuntimeError('有待查指令时整纸签存应返回 202')
    controls.restore()
    reopened = confirm_paper(db, pending_form, rig)
    if reopened.receipt is None or reopened.receipt.press_id != pending_form.action_id:
        raise RuntimeError('重开续办应凭原确认号受理')
    if controls.physical_strokes() != (
            (0, 0, 'red', mark_for_action(red.receipt.press_id)),
            (2, 0, 'blue', mark_for_action(pending_form.action_id))):
        raise RuntimeError('外接纸实际冲程与演练不符')
    review = review_paper(db, fit_id)
    if review.state != 'signed':
        raise RuntimeError('待查结清后应可签存')
    signoff = get_paper_signoff(db, _signoff_id(db, paper.paper_id))
    expected_report = {'is_match': False, 'layers': [
        {'layer': 'blue', 'missing': [[0, 0]], 'extra': []},
        {'layer': 'red', 'missing': [], 'extra': []},
    ]}
    if signoff['report'] != expected_report:
        raise RuntimeError('整纸逐层差异与演练不符')
    return paper, signoff


def get_receipt_safe(db, action_id):
    return get_receipt(db, action_id)


def _signoff_id(db, paper_id):
    row = db.execute('SELECT id FROM paper_signoffs WHERE paper_id = ?', (paper_id,)).fetchone()
    return row[0]
