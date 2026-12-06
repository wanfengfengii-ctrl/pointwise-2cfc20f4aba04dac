from press.impression import Impression
from press.ledger import find_accepted_action, record_strike
from press.overprint import derive_ink_hits
from press.receipt import Receipt


class StrikeConflict(ValueError):
    """An existing action was submitted with different parameters."""


def replay_strike(db, action_id, fit_id, table_cell, layer):
    accepted = find_accepted_action(db, action_id)
    if accepted is None:
        return None
    if not accepted.matches(fit_id, table_cell, layer):
        raise StrikeConflict('已办动作号的原参数不同')
    return Receipt(accepted.impression)


def strike(db, action_id, fit_id, edition, table_cell, paper_cell, layer):
    """Record a qualified action inside the workbench admission transaction."""
    if not db.in_transaction:
        raise RuntimeError('试压须在确认事务中办理')
    hits = derive_ink_hits(edition, paper_cell, (layer,))
    impression = Impression(action_id, fit_id, edition.edition_id, table_cell, paper_cell, layer, hits)
    return Receipt(record_strike(db, impression).impression)
