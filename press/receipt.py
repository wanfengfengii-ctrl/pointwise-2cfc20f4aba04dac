from dataclasses import dataclass

from press.impression import Impression
from press.ledger import load_impression


@dataclass(frozen=True)
class Receipt:
    impression: Impression

    @property
    def press_id(self):
        return self.impression.press_id

    def payload(self):
        return {'press_id': self.press_id, 'state': 'accepted', 'impression': self.impression.payload()}


def get_receipt(db, press_id):
    impression = load_impression(db, press_id)
    return None if impression is None else Receipt(impression)
