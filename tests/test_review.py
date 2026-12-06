from plates.edition import freeze, parse_layout
from plates.layout import Cell
from plates.templates import save_template
from press.impression import Impression, InkHit
from press.overprint import merge_ink_hits
from press.receipt import get_receipt
from review.archive import get_review_packet, get_signoff
from review.comparison import compare_impression
from review.signoff import ReviewRejected, accept_impression
from tests.support import WorkshopCase, daily_layout
from workbench.choices import Choice
from workbench.confirmation import confirm
from workbench.view import preview


class ReviewTests(WorkshopCase):
    def _press_red(self, fit):
        current = preview(self.db, fit.fit_id, Choice(Cell(0, 0), 'red'))
        result = confirm(self.db, current.form)
        self.assertIsNotNone(result.receipt)
        return result.receipt

    def test_compare_layers(self):
        edition, fit = self.setup_fit()
        receipt = self._press_red(fit)
        signoff = accept_impression(self.db, edition.edition_id, receipt.press_id)
        self.assertEqual(signoff.report.payload(), {'is_match': False, 'layers': [
            {'layer': 'blue', 'missing': [[0, 0]], 'extra': []},
            {'layer': 'red', 'missing': [], 'extra': []},
        ]})
        self.assertEqual(get_signoff(self.db, signoff.signoff_id), signoff)
        packet = get_review_packet(self.db, signoff.signoff_id)
        self.assertEqual(packet.edition, edition)
        self.assertEqual(packet.receipt, receipt)

    def test_layer_diff(self):
        data = daily_layout()
        data['layers'] = {'blue': [[2, 0]], 'red': [[0, 1], [2, 0], [1, 0]]}
        edition, fit = self.setup_fit(data)
        wrong_color = InkHit(Cell(2, 0), 'green')
        same_grid_wrong_layer = InkHit(Cell(0, 1), 'blue')
        hits = merge_ink_hits([wrong_color, same_grid_wrong_layer], [wrong_color])
        self.assertEqual(hits, (same_grid_wrong_layer, wrong_color))
        impression = Impression(1, fit.fit_id, edition.edition_id, Cell(0, 1), Cell(0, 1), 'blue', hits)
        report = compare_impression(edition, impression)
        self.assertEqual(report.payload(), {'is_match': False, 'layers': [
            {'layer': 'blue', 'missing': [[2, 0]], 'extra': [[0, 1]]},
            {'layer': 'green', 'missing': [], 'extra': [[2, 0]]},
            {'layer': 'red', 'missing': [[1, 0], [2, 0], [0, 1]], 'extra': []},
        ]})

    def test_matching_impression_with_empty_layer(self):
        data = daily_layout()
        data['layers']['blue'] = []
        edition, fit = self.setup_fit(data)
        signed = accept_impression(self.db, edition.edition_id, self._press_red(fit).press_id)
        self.assertTrue(signed.report.is_match)
        self.assertEqual(signed.report.layers[0].layer, 'blue')
        self.assertEqual(signed.report.layers[0].missing, ())

    def test_fixed_packet(self):
        edition, fit = self.setup_fit()
        first = self._press_red(fit)
        signoff = accept_impression(self.db, edition.edition_id, first.press_id)
        packet = get_review_packet(self.db, signoff.signoff_id)
        changed = daily_layout()
        changed['layers']['blue'] = [[2, 2]]
        draft = save_template(self.db, '课堂', *parse_layout(changed))
        newer = freeze(self.db, draft.frame, draft.layers, draft.marks)
        self.assertNotEqual(edition.edition_id, newer.edition_id)
        self.assertEqual(get_review_packet(self.db, signoff.signoff_id), packet)
        self.assertEqual(packet.edition.edition_id, edition.edition_id)
        self.assertEqual(packet.signoff.report.layers[0].missing, (Cell(0, 0),))
        self.assertEqual(packet.receipt, first)

    def test_no_unsigned_sample(self):
        edition, fit = self.setup_fit(observe=False)
        current = preview(self.db, fit.fit_id, Choice(Cell(0, 0), 'red'))
        self.assertEqual(current.state, 'pending')
        with self.assertRaisesRegex(ReviewRejected, '正式印样'):
            accept_impression(self.db, edition.edition_id, current.form.action_id)
        self.assertIsNone(get_receipt(self.db, current.form.action_id))
        self.assertIsNone(get_review_packet(self.db, 1))
        self.assertEqual(self.db.execute('SELECT count(*) FROM signoffs').fetchone()[0], 0)

    def test_edition_mismatch(self):
        edition, fit = self.setup_fit()
        receipt = self._press_red(fit)
        changed = daily_layout()
        changed['layers']['blue'] = [[2, 2]]
        wrong = freeze(self.db, *parse_layout(changed))
        with self.assertRaisesRegex(ReviewRejected, '归属不符'):
            accept_impression(self.db, wrong.edition_id, receipt.press_id)
        self.assertEqual(self.db.execute('SELECT count(*) FROM signoffs').fetchone()[0], 0)
        accepted = accept_impression(self.db, edition.edition_id, receipt.press_id)
        self.assertEqual(get_review_packet(self.db, accepted.signoff_id).receipt, receipt)
