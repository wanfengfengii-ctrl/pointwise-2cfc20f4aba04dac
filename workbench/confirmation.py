from dataclasses import dataclass

from press.receipt import Receipt
from press.strike import StrikeConflict, replay_strike, strike
from workbench.forms import get_offered_action
from workbench.view import Preview, evaluate_preview, offer_preview


@dataclass(frozen=True)
class ConfirmationResult:
    state: str
    receipt: Receipt | None = None
    preview: Preview | None = None


def confirm(db, form):
    with db:
        db.execute('BEGIN IMMEDIATE')
        choice = form.choice
        receipt = replay_strike(db, form.action_id, form.fit_id, choice.table_cell, choice.layer)
        if receipt is not None:
            return ConfirmationResult('accepted', receipt=receipt)
        offered = get_offered_action(db, form.action_id)
        if offered.form != form:
            raise StrikeConflict('确认参数与原工作页不一致')
        current = evaluate_preview(db, form.fit_id, choice)
        if current.effect is None:
            return ConfirmationResult(current.state, preview=offer_preview(db, current))
        if current.effect != offered.effect:
            return ConfirmationResult('review', preview=offer_preview(db, current))
        receipt = strike(db, form.action_id, form.fit_id, current.edition,
                         choice.table_cell, current.effect.paper_cell, choice.layer)
        return ConfirmationResult('accepted', receipt=receipt)
