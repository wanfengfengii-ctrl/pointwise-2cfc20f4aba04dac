import json
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from urllib.parse import urlencode

from press.rig import RigControls
from tests.support import confirmation_fields, daily_layout, running_workbench
from workbench.http import connect_database


class PressPaperTests(TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.directory = Path(directory)
        self.db_path = self.directory / 'workshop.sqlite3'
        self.press_path = Path(str(self.db_path) + '.press')
        self.learner, self.assistant = self.enterContext(running_workbench(self.db_path))

    def _daily_fit(self):
        status, edition = self.assistant.post('/freeze', daily_layout())
        self.assertEqual(status, 201)
        self.edition_id = edition['edition_id']
        status, fit = self.assistant.post('/fits', {'edition_id': self.edition_id})
        self.assertEqual(status, 201)
        fit_id = fit['fit_id']
        status, fit = self.assistant.post(f'/fits/{fit_id}/readings',
                                          {'kind': 'mark', 'cell': [0, 0], 'code': '梨'})
        self.assertEqual((status, fit['state']), (201, 'unique'))
        return fit_id

    def _form(self, fit_id, x=0, y=0, layer='red'):
        status, body = self.learner.get('/workbench?' + urlencode(
            {'fit_id': fit_id, 'x': x, 'y': y, 'layer': layer}))
        self.assertEqual(status, 200)
        return confirmation_fields(body)

    def _register(self, fit_id):
        status, body = self.learner.submit_empty(f'/fits/{fit_id}/press-paper')
        self.assertEqual(status, 201, body)
        self.assertIn(f'/workbench?fit_id={fit_id}', body)
        return body

    def _physical(self):
        return RigControls(self.press_path).physical_strokes()

    def _counter(self):
        return RigControls(self.press_path).read().counter

    def test_registration_requires_unique_orientation_and_clean_paper(self):
        status, edition = self.assistant.post('/freeze', daily_layout())
        status, fit = self.assistant.post('/fits', {'edition_id': edition['edition_id']})
        fit_id = fit['fit_id']
        self.assertEqual(self.learner.submit_empty(f'/fits/{fit_id}/press-paper')[0], 409)
        self.assertEqual(self.assistant.post(f'/fits/{fit_id}/readings',
                                             {'kind': 'mark', 'cell': [0, 0], 'code': '梨'})[0], 201)
        self._register(fit_id)
        self.assertEqual(self.learner.submit_empty(f'/fits/{fit_id}/press-paper')[0], 409)
        other = self._daily_fit()
        self.assertEqual(self.learner.submit_empty(f'/fits/{other}/press-paper')[0], 409)
        self.assertEqual(self.assistant.post(f'/fits/{fit_id}/readings',
                                             {'kind': 'mark', 'cell': [2, 2], 'code': '月'})[0], 409)

    def test_registration_rejects_fit_with_impression_and_bad_form(self):
        fit_id = self._daily_fit()
        form = self._form(fit_id)
        self.assertIn('压印成功', self.learner.submit(form)[1])
        self.assertEqual(self.learner.submit_empty(f'/fits/{fit_id}/press-paper')[0], 409)
        unknown = fit_id + 5
        self.assertEqual(self.learner.submit_empty(f'/fits/{unknown}/press-paper')[0], 404)
        status, _ = self.learner.request(
            'POST', f'/fits/{fit_id}/press-paper', b'unexpected=1',
            'application/x-www-form-urlencoded')
        self.assertEqual(status, 400)
        status, _ = self.learner.request('POST', f'/fits/{fit_id}/press-paper', b'{}', 'application/json')
        self.assertEqual(status, 400)

    def test_full_trial_after_fault_and_drop_with_reopen(self):
        fit_id = self._daily_fit()
        self._register(fit_id)
        red = self._form(fit_id, 0, 0, 'red')
        self.assertIn('压印成功', self.learner.submit(red)[1])
        self.assertEqual(self._physical(), ((0, 0, 'red', f"A{red['action_id']}"),))
        operator = RigControls(self.press_path)
        blue_forms = []
        # Each drill ends with exactly one physical press on paper; 'drop' has no
        # stroke before the reopen reissue, 'after' has its stroke at the lost answer.
        for mode, strokes_before_restore in (('after', 1), ('drop', 0)):
            with self.subTest(mode=mode):
                blue = self._form(fit_id, 2, 0, 'blue')
                blue_forms.append(blue)
                before = len(self._physical())
                operator.fault_next(mode)
                status, body = self.learner.submit(blue)
                self.assertEqual(status, 202)
                self.assertIn('data-state="inquiry"', body)
                self.assertEqual(confirmation_fields(body), blue)
                self.assertEqual(self.learner.get('/receipts/' + blue['action_id'])[0], 404)
                self.assertEqual(len(self._physical()) - before, strokes_before_restore)
                status, pending = self.learner.submit_empty(f'/fits/{fit_id}/paper-review')
                self.assertEqual(status, 202)
                self.assertIn(f'/workbench?fit_id={fit_id}', pending)
                operator.restore()
                status, body = self.learner.submit(blue)
                self.assertEqual(status, 200)
                self.assertIn('压印成功', body)
                status, receipt = self.learner.get('/receipts/' + blue['action_id'])
                self.assertEqual(status, 200)
                self.assertEqual(receipt['impression']['ink_hits'], [])
                self.assertEqual(receipt['impression']['paper_cell'], [2, 0])
                # Reissue after a confirmed-dead instruction still yields one paper press.
                self.assertEqual(len(self._physical()) - before, 1)
                self.assertIn('压印成功', self.learner.submit(blue)[1])
                self.assertEqual(len(self._physical()) - before, 1)
        status, body = self.learner.submit_empty(f'/fits/{fit_id}/paper-review')
        self.assertEqual(status, 201)
        signoff_id = int(body.split('id="signoff-id">')[1].split('<')[0])
        status, signoff = self.learner.get(f'/paper-reviews/{signoff_id}')
        self.assertEqual(status, 200)
        self.assertEqual(signoff['fit_id'], fit_id)
        self.assertEqual(signoff['edition_id'], self.edition_id)
        self.assertEqual(signoff['orientation'], 'upright')
        self.assertEqual([item['layer'] for item in signoff['actions']], ['red', 'blue', 'blue'])
        self.assertEqual([item['paper_cell'] for item in signoff['actions']], [[0, 0], [2, 0], [2, 0]])
        self.assertTrue(all(item['evidence'] for item in signoff['actions']))
        self.assertEqual(signoff['report'], {'is_match': False, 'layers': [
            {'layer': 'blue', 'missing': [[0, 0]], 'extra': []},
            {'layer': 'red', 'missing': [], 'extra': []},
        ]})
        self.assertEqual(self.learner.submit_empty(f'/fits/{fit_id}/paper-review')[0], 409)
        self.assertEqual(self.learner.get(f'/paper-reviews/{signoff_id + 1}')[0], 404)
        new_form = self._form(fit_id, 0, 0, 'red')
        self.assertEqual(self.learner.submit(new_form)[0], 409)
        self.assertEqual(self.assistant.post('/reviews',
                         {'edition_id': self.edition_id, 'press_id': int(red['action_id'])})[0], 409)
        with closing(connect_database(self.db_path)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM impressions').fetchone()[0], 3)
        with running_workbench(self.db_path) as (learner, _):
            status, reopened = learner.get(f'/paper-reviews/{signoff_id}')
            self.assertEqual(status, 200)
            self.assertEqual(reopened, signoff)
            self.assertIn('压印成功', learner.submit(red)[1])
            self.assertEqual(learner.get('/receipts/' + red['action_id'])[0], 200)
            self.assertEqual(learner.submit(new_form)[0], 409)

    def test_pending_blocks_other_action_and_same_id_continues(self):
        fit_id = self._daily_fit()
        self._register(fit_id)
        operator = RigControls(self.press_path)
        operator.fault_next('delay')
        blue = self._form(fit_id, 2, 0, 'blue')
        self.assertEqual(self.learner.submit(blue)[0], 202)
        other = self._form(fit_id, 0, 0, 'red')
        self.assertNotEqual(other['action_id'], blue['action_id'])
        self.assertEqual(self.learner.submit(other)[0], 409)
        self.assertEqual(self.learner.submit({**blue, 'layer': 'red'})[0], 409)
        self.assertEqual(self._physical(), ())
        operator.restore()
        status, body = self.learner.submit(blue)
        self.assertEqual((status, '压印成功' in body), (200, True))
        self.assertEqual(self._physical(), ((2, 0, 'blue', f"A{blue['action_id']}"),))

    def test_delayed_pulse_released_before_isolation_still_one_stroke(self):
        fit_id = self._daily_fit()
        self._register(fit_id)
        operator = RigControls(self.press_path)
        operator.fault_next('delay')
        blue = self._form(fit_id, 2, 0, 'blue')
        self.assertEqual(self.learner.submit(blue)[0], 202)
        # The workbench must not have isolated yet: the delayed instruction can still land.
        import sqlite3
        with closing(sqlite3.connect(self.press_path)) as rig_db:
            self.assertEqual(rig_db.execute('SELECT count(*) FROM delayed').fetchone()[0], 1)
        self.assertEqual(operator.release(1), 1)
        operator.restore()
        self.assertIn('压印成功', self.learner.submit(blue)[1])
        self.assertEqual(self._physical(), ((2, 0, 'blue', f"A{blue['action_id']}"),))

    def test_isolation_discards_delayed_pulse_before_reissue(self):
        fit_id = self._daily_fit()
        self._register(fit_id)
        operator = RigControls(self.press_path)
        operator.fault_next('delay')
        blue = self._form(fit_id, 2, 0, 'blue')
        self.assertEqual(self.learner.submit(blue)[0], 202)
        operator.restore()
        # No release: retry isolates the stale channel, discards the delayed pulse, reissues once.
        self.assertIn('压印成功', self.learner.submit(blue)[1])
        self.assertEqual(self._physical(), ((2, 0, 'blue', f"A{blue['action_id']}"),))
        self.assertGreaterEqual(RigControls(self.press_path).read().channel, 2)

    def test_idle_steps_do_not_create_impression_and_counter_advances(self):
        fit_id = self._daily_fit()
        self._register(fit_id)
        operator = RigControls(self.press_path)
        self.assertTrue(operator.idle_step())
        self.assertTrue(operator.idle_step())
        self.assertEqual(self._counter(), 2)
        operator.fault_next('drop')
        blue = self._form(fit_id, 2, 0, 'blue')
        self.assertEqual(self.learner.submit(blue)[0], 202)
        operator.restore()
        self.assertTrue(operator.idle_step())
        self.assertIn('压印成功', self.learner.submit(blue)[1])
        self.assertEqual(len(self._physical()), 1)
        status, receipt = self.learner.get('/receipts/' + blue['action_id'])
        self.assertEqual(status, 200)
        self.assertEqual(receipt['impression']['ink_hits'], [])

    def test_review_without_impression_conflicts(self):
        fit_id = self._daily_fit()
        self._register(fit_id)
        self.assertEqual(self.learner.submit_empty(f'/fits/{fit_id}/paper-review')[0], 409)

    def test_same_blank_cell_pressed_twice_is_two_actions_one_ink_cell(self):
        fit_id = self._daily_fit()
        self._register(fit_id)
        first = self._form(fit_id, 2, 0, 'blue')
        self.assertIn('压印成功', self.learner.submit(first)[1])
        second = self._form(fit_id, 2, 0, 'blue')
        self.assertNotEqual(first['action_id'], second['action_id'])
        self.assertIn('压印成功', self.learner.submit(second)[1])
        self.assertEqual(len(self._physical()), 2)
        status, body = self.learner.submit_empty(f'/fits/{fit_id}/paper-review')
        self.assertEqual(status, 201)
        signoff_id = int(body.split('id="signoff-id">')[1].split('<')[0])
        _, signoff = self.learner.get(f'/paper-reviews/{signoff_id}')
        self.assertEqual([item['action_id'] for item in signoff['actions']],
                         [int(first['action_id']), int(second['action_id'])])
        self.assertTrue(all(item['paper_cell'] == [2, 0] for item in signoff['actions']))
        # Merged whole-paper ink still has no blue cell; blue top-left remains missing.
        self.assertEqual(signoff['report']['layers'],
                         [{'layer': 'blue', 'missing': [[0, 0]], 'extra': []},
                          {'layer': 'red', 'missing': [[0, 0]], 'extra': []}])

    def test_legacy_review_guarded_even_for_unknown_press_id(self):
        fit_id = self._daily_fit()
        self._register(fit_id)
        # An unknown press id on the registered fit's edition is still refused, not 422.
        status, body = self.assistant.post('/reviews',
                                           {'edition_id': self.edition_id, 'press_id': 999})
        self.assertEqual(status, 409)

    def test_interlock_idle_steps_still_allow_uncertain_drill(self):
        fit_id = self._daily_fit()
        self._register(fit_id)
        operator = RigControls(self.press_path)
        operator.interlock(True)
        self.assertFalse(operator.idle_step())
        operator.fault_next('drop')
        blue = self._form(fit_id, 2, 0, 'blue')
        self.assertEqual(self.learner.submit(blue)[0], 202)
        operator.restore()
        self.assertIn('压印成功', self.learner.submit(blue)[1])
        self.assertEqual(self._physical(), ((2, 0, 'blue', f"A{blue['action_id']}"),))

    def test_unregistered_fit_keeps_rig_untouched(self):
        fit_id = self._daily_fit()
        form = self._form(fit_id)
        self.assertIn('压印成功', self.learner.submit(form)[1])
        # No paper means the rig never receives a pulse.
        self.assertEqual(RigControls(self.press_path).physical_strokes(), ())

    def test_normal_fit_keeps_legacy_behavior(self):
        fit_id = self._daily_fit()
        form = self._form(fit_id)
        self.assertIn('压印成功', self.learner.submit(form)[1])
        status, signed = self.assistant.post('/reviews',
                                             {'edition_id': self.edition_id,
                                              'press_id': int(form['action_id'])})
        self.assertEqual(status, 201)
        self.assertEqual(self.learner.get(f"/reviews/{signed['signoff_id']}")[0], 200)

    def test_unknown_paper_routes_404(self):
        self.assertEqual(self.learner.submit_empty('/fits/999/press-paper')[0], 404)
        self.assertEqual(self.learner.submit_empty('/fits/999/paper-review')[0], 404)
        self.assertEqual(self.learner.get('/paper-reviews/1')[0], 404)
