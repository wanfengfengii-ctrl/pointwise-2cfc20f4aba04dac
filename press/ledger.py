import json
from dataclasses import dataclass

from plates.layout import cell_from_pair
from press.impression import Impression, InkHit


@dataclass(frozen=True)
class AcceptedStrike:
    impression: Impression

    def matches(self, fit_id, table_cell, layer):
        ink = self.impression
        return (ink.fit_id, ink.table_cell, ink.layer) == (fit_id, table_cell, layer)


def create_press_tables(db):
    db.execute('''CREATE TABLE IF NOT EXISTS impressions (
        press_id INTEGER PRIMARY KEY REFERENCES offered_actions(id),
        fit_id INTEGER NOT NULL REFERENCES fits(id),
        edition_id INTEGER NOT NULL REFERENCES editions(id),
        table_cell TEXT NOT NULL,
        paper_cell TEXT NOT NULL,
        layer TEXT NOT NULL,
        ink_hits TEXT NOT NULL
    )''')


def record_strike(db, impression):
    db.execute('''INSERT INTO impressions
        (press_id, fit_id, edition_id, table_cell, paper_cell, layer, ink_hits)
        VALUES (?, ?, ?, ?, ?, ?, ?)''', (
        impression.press_id, impression.fit_id, impression.edition_id,
        json.dumps(impression.table_cell.pair()), json.dumps(impression.paper_cell.pair()),
        impression.layer, json.dumps([hit.payload() for hit in impression.ink_hits], ensure_ascii=False),
    ))
    return AcceptedStrike(impression)


def load_impression(db, press_id):
    row = db.execute('''SELECT press_id, fit_id, edition_id, table_cell, paper_cell, layer, ink_hits
        FROM impressions WHERE press_id = ?''', (press_id,)).fetchone()
    if row is None:
        return None
    hits = tuple(InkHit(cell_from_pair(hit['cell']), hit['layer']) for hit in json.loads(row[6]))
    return Impression(row[0], row[1], row[2], cell_from_pair(json.loads(row[3])),
                      cell_from_pair(json.loads(row[4])), row[5], hits)


def find_accepted_action(db, action_id):
    impression = load_impression(db, action_id)
    return None if impression is None else AcceptedStrike(impression)
