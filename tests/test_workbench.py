from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from urllib.parse import urlencode

from tests.support import ambiguous_layout, confirmation_fields, daily_layout, running_workbench, scenario
from workbench.http import connect_database


class WorkbenchTests(TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.db_path = Path(directory) / 'workshop.sqlite3'
        self.learner, self.assistant = self.enterContext(running_workbench(self.db_path))

    def _fit(self, ambiguous=False):
        data = ambiguous_layout() if ambiguous else daily_layout()
        status, edition = self.assistant.post('/freeze', data)
        self.assertEqual(status, 201)
        status, fit = self.assistant.post('/fits', {'edition_id': edition['edition_id']})
        self.assertEqual(status, 201)
        fit_id = fit['fit_id']
        marks = data['marks'] if ambiguous else data['marks'][:1]
        for mark in marks:
            status, fit = self.assistant.post(f'/fits/{fit_id}/readings', {'kind': 'mark', **mark})
            self.assertEqual(status, 201)
        self.assertEqual(fit['state'], 'ambiguous' if ambiguous else 'unique')
        return fit_id

    def _preview(self, fit_id, x=0, y=0, layer='red'):
        query = urlencode({'fit_id': fit_id, 'x': x, 'y': y, 'layer': layer})
        status, body = self.learner.get('/workbench?' + query)
        self.assertEqual(status, 200)
        return body, confirmation_fields(body)

    def _back(self, fit_id):
        status, result = self.assistant.post(f'/fits/{fit_id}/readings', {'kind': 'back', 'orientation': 'half-turn'})
        self.assertEqual(status, 201)
        return result

    def _impression_count(self, fit_id):
        with closing(connect_database(self.db_path)) as db:
            return db.execute('SELECT count(*) FROM impressions WHERE fit_id = ?', (fit_id,)).fetchone()[0]

    def _receipt(self, form):
        status, receipt = self.learner.get('/receipts/' + form['action_id'])
        self.assertEqual(status, 200)
        return receipt

    def _accept(self, form):
        status, body = self.learner.submit(form)
        self.assertEqual(status, 200)
        self.assertIn('data-state="accepted"', body)
        self.assertIn(f'<span id="press-id">{form["action_id"]}</span>', body)
        return self._receipt(form)

    def test_unique_confirm(self):
        fit_id = self._fit()
        body, form = self._preview(fit_id)
        self.assertIn('data-state="ready"', body)
        self.assertIn('纸面 (0, 0) · red · 着色', body)
        receipt = self._accept(form)
        impression = receipt['impression']
        self.assertEqual((impression['fit_id'], impression['table_cell'], impression['paper_cell'], impression['layer']),
                         (fit_id, [0, 0], [0, 0], 'red'))
        self.assertEqual(impression['ink_hits'], [{'cell': [0, 0], 'layer': 'red'}])
        self.assertEqual(self._impression_count(fit_id), 1)

    def test_blank_layer_still_records_paper_cell(self):
        fit_id = self._fit()
        body, form = self._preview(fit_id, 2, 0, 'blue')
        self.assertIn('纸面 (2, 0) · blue · 该层此格无墨', body)
        ink = self._accept(form)['impression']
        self.assertEqual((ink['paper_cell'], ink['layer'], ink['ink_hits']), ([2, 0], 'blue', []))

    def test_center_after_read(self):
        fit_id = self._fit(ambiguous=True)
        body, original = self._preview(fit_id, 1, 1)
        self.assertIn('data-state="ready"', body)
        self.assertIn('纸面 (1, 1) · red · 着色', body)
        self.assertEqual(self._impression_count(fit_id), 0)
        self.assertEqual(self._back(fit_id)['candidates'], ['half-turn'])
        receipt = self._accept(original)
        ink = receipt['impression']
        self.assertEqual(ink['ink_hits'], [{'cell': [1, 1], 'layer': 'red'}])
        self.assertEqual(ink['paper_cell'], [1, 1])
        self.assertEqual(ink['layer'], 'red')
        self.assertEqual(self._impression_count(fit_id), 1)
        again = self._receipt(original)
        self.assertEqual(again, receipt)
        scenario('n5', {'table_cell': [1, 1], 'layer': 'red', 'later_back': 'half-turn'},
                 {'paper_cell': [1, 1], 'layer': 'red'}, {'paper_cell': ink['paper_cell'], 'layer': ink['layer']},
                 {'count': 1, 'same_receipt': True}, {'count': self._impression_count(fit_id), 'same_receipt': again == receipt},
                 ['fitting/orientation.py', 'workbench/view.py', 'workbench/confirmation.py', 'press/receipt.py'],
                 '三格纸的中心在正放和半转下都是 (1,1)，红层校样在此格有墨。')

    def test_corner_needs_confirmation(self):
        fit_id = self._fit(ambiguous=True)
        body, original = self._preview(fit_id)
        self.assertIn('data-state="pending"', body)
        self.assertNotIn('id="paper-effect"', body)
        status, unchanged = self.learner.submit(original)
        self.assertEqual(status, 200)
        self.assertIn('data-state="pending"', unchanged)
        self.assertEqual(self._impression_count(fit_id), 0)
        self.assertEqual(self._back(fit_id)['candidates'], ['half-turn'])
        status, review = self.learner.submit(original)
        self.assertEqual(status, 200)
        self.assertIn('data-state="review"', review)
        self.assertIn('重新确认', review)
        self.assertIn('纸面 (2, 2) · red · 着色', review)
        revised = confirmation_fields(review)
        self.assertNotEqual(original['action_id'], revised['action_id'])
        self.assertEqual({k: original[k] for k in ('x', 'y', 'layer', 'fit_id')},
                         {k: revised[k] for k in ('x', 'y', 'layer', 'fit_id')})
        before = self._impression_count(fit_id)
        self.assertEqual(before, 0)
        old_status, _ = self.learner.get('/receipts/' + original['action_id'])
        self.assertEqual(old_status, 404)
        receipt = self._accept(revised)
        ink = receipt['impression']
        self.assertEqual(ink['table_cell'], [0, 0])
        self.assertEqual(ink['paper_cell'], [2, 2])
        self.assertEqual(ink['ink_hits'], [{'cell': [2, 2], 'layer': 'red'}])
        self.assertEqual(self._impression_count(fit_id), 1)
        self.assertEqual(self._accept(revised), receipt)
        self.assertEqual(self._impression_count(fit_id), 1)
        scenario('n6', {'table_cell': [0, 0], 'layer': 'red', 'later_back': 'half-turn'},
                 {'original_receipt_status': 404, 'count_before_new_confirmation': 0},
                 {'original_receipt_status': old_status, 'count_before_new_confirmation': before},
                 {'paper_cell': [2, 2], 'count': 1},
                 {'paper_cell': ink['paper_cell'], 'count': self._impression_count(fit_id)},
                 ['fitting/placement.py', 'workbench/forms.py', 'workbench/confirmation.py', 'press/ledger.py'],
                 '左上在两种放向下分别落两纸角。半转后左上只落右下，旧页没有承诺该落点。')

    def test_retry(self):
        fit_id = self._fit()
        _, form = self._preview(fit_id)
        first = self._accept(form)
        self.assertEqual(self._accept(form), first)
        self.assertEqual(self._impression_count(fit_id), 1)

    def test_reuse_changed(self):
        fit_id = self._fit()
        _, form = self._preview(fit_id)
        first = self._accept(form)
        for changed in ({'layer': 'blue'}, {'x': '1'}, {'fit_id': str(fit_id + 1)}):
            with self.subTest(changed=changed):
                self.assertEqual(self.learner.submit({**form, **changed})[0], 409)
        self.assertEqual(self._receipt(form), first)
        self.assertEqual(self._impression_count(fit_id), 1)

    def test_receipt_after_conflict(self):
        fit_id = self._fit()
        _, form = self._preview(fit_id)
        first = self._accept(form)
        self.assertEqual(self._back(fit_id)['state'], 'conflict')
        view, _ = self._preview(fit_id)
        self.assertIn('定位矛盾', view)
        self.assertEqual(self._receipt(form), first)
        self.assertEqual(self._accept(form), first)
        self.assertEqual(self._impression_count(fit_id), 1)
