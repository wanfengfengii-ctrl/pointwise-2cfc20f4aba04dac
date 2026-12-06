import json
from dataclasses import dataclass

from plates.edition import get_edition
from press.receipt import get_receipt
from review.comparison import ReviewReport, compare_impression


class ReviewRejected(ValueError):
    """The declared source is unsuitable for a signed review."""


@dataclass(frozen=True)
class Signoff:
    signoff_id: int
    edition_id: int
    press_id: int
    report: ReviewReport

    def payload(self):
        return {'signoff_id': self.signoff_id, 'edition_id': self.edition_id,
                'press_id': self.press_id, 'report': self.report.payload()}


def create_signoff_tables(db):
    db.execute('''CREATE TABLE IF NOT EXISTS signoffs (
        id INTEGER PRIMARY KEY,
        edition_id INTEGER NOT NULL REFERENCES editions(id),
        press_id INTEGER NOT NULL REFERENCES impressions(press_id),
        report TEXT NOT NULL
    )''')


def accept_impression(db, edition_id, press_id):
    with db:
        db.execute('BEGIN IMMEDIATE')
        receipt = get_receipt(db, press_id)
        if receipt is None:
            raise ReviewRejected('没有可核收的正式印样')
        if receipt.impression.edition_id != edition_id:
            raise ReviewRejected('指定冻结版与正式印样归属不符')
        edition = get_edition(db, edition_id)
        report = compare_impression(edition, receipt.impression)
        cursor = db.execute('INSERT INTO signoffs(edition_id, press_id, report) VALUES (?, ?, ?)',
                            (edition_id, press_id, json.dumps(report.payload(), ensure_ascii=False)))
        return Signoff(cursor.lastrowid, edition_id, press_id, report)
