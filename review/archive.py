import json
from dataclasses import dataclass

from plates.edition import Edition, get_edition
from press.receipt import Receipt, get_receipt
from review.comparison import ReviewReport
from review.signoff import Signoff


@dataclass(frozen=True)
class ReviewPacket:
    signoff: Signoff
    edition: Edition
    receipt: Receipt

    def payload(self):
        return {'signoff': self.signoff.payload(), 'edition': self.edition.payload(),
                'receipt': self.receipt.payload()}


def get_signoff(db, signoff_id):
    row = db.execute('SELECT edition_id, press_id, report FROM signoffs WHERE id = ?', (signoff_id,)).fetchone()
    if row is None:
        return None
    return Signoff(signoff_id, row[0], row[1], ReviewReport.from_payload(json.loads(row[2])))


def get_review_packet(db, signoff_id):
    signoff = get_signoff(db, signoff_id)
    if signoff is None:
        return None
    edition = get_edition(db, signoff.edition_id)
    receipt = get_receipt(db, signoff.press_id)
    if receipt is None:
        raise RuntimeError(f'核收件 {signoff_id} 缺少原印样')
    return ReviewPacket(signoff, edition, receipt)
