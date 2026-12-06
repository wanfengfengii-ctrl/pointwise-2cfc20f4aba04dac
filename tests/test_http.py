from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from tests.support import confirmation_fields, daily_layout, running_workbench


class HTTPWorkflowTests(TestCase):
    def test_workshop_roles_and_reopen(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'workshop.sqlite3'
            with running_workbench(path) as (learner, assistant):
                draft = {'name': 'class', **daily_layout()}
                self.assertEqual(assistant.post('/templates', draft), (200, draft))
                self.assertEqual(assistant.get('/templates?name=class'), (200, draft))
                status, edition = assistant.post('/freeze', {'template': 'class'})
                self.assertEqual(status, 201)
                edition_id = edition['edition_id']
                bad_draft = {**draft, 'layers': {'red': [[3, 0]], 'blue': [[0, 0]]}}
                self.assertEqual(assistant.post('/templates', bad_draft)[0], 200)
                self.assertEqual(assistant.post('/freeze', {'template': 'class'})[0], 400)
                self.assertEqual(assistant.get(f'/editions/{edition_id}'), (200, edition))
                self.assertEqual(assistant.get(f'/editions/{edition_id + 1}')[0], 404)
                status, fit = assistant.post('/fits', {'edition_id': edition_id})
                self.assertEqual(status, 201)
                fit_id = fit['fit_id']
                self.assertEqual(fit['state'], 'waiting')
                self.assertIn(f'/workbench?fit_id={fit_id}', learner.get('/')[1])
                self.assertEqual(learner.get('/workbench?fit_id=999')[0], 404)
                self.assertEqual(learner.get(f'/workbench?fit_id={fit_id}&x=3&y=0&layer=red')[0], 400)
                _, pending_page = learner.get(f'/workbench?fit_id={fit_id}&x=0&y=0&layer=red')
                pending = confirmation_fields(pending_page)
                self.assertEqual(assistant.post('/reviews', {'edition_id': edition_id, 'press_id': int(pending['action_id'])})[0], 422)
                self.assertEqual(assistant.get('/reviews/1')[0], 404)
                self.assertEqual(assistant.post(f'/fits/{fit_id}/readings', {'kind': 'back', 'orientation': 'sideways'})[0], 400)
                self.assertEqual(assistant.get(f'/fits/{fit_id}')[1]['readings'], [])
                status, fit = assistant.post(f'/fits/{fit_id}/readings', {'kind': 'mark', 'cell': [0, 0], 'code': '梨'})
                self.assertEqual((status, fit['state']), (201, 'unique'))
                self.assertIn('data-state="review"', learner.submit(pending)[1])
                _, html = learner.get(f'/workbench?fit_id={fit_id}&x=0&y=0&layer=red')
                form = confirmation_fields(html)
                self.assertEqual(learner.submit({**form, 'layer': 'blue'})[0], 409)
                self.assertEqual(learner.get('/receipts/' + form['action_id'])[0], 404)
                self.assertIn('压印成功', learner.submit(form)[1])
                press_id = int(form['action_id'])
                status, signed = assistant.post('/reviews', {'edition_id': edition_id, 'press_id': press_id})
                self.assertEqual(status, 201)
                self.assertEqual(signed['report']['layers'][0], {'layer': 'blue', 'missing': [[0, 0]], 'extra': []})
                signoff_id = signed['signoff_id']
                status, packet = assistant.get(f'/reviews/{signoff_id}')
                self.assertEqual(status, 200)
                self.assertEqual(packet['edition'], edition)
                self.assertEqual(packet['receipt']['press_id'], press_id)
            with running_workbench(path) as (learner, assistant):
                self.assertEqual(assistant.get(f'/reviews/{signoff_id}'), (200, packet))
                self.assertIn('压印成功', learner.submit(form)[1])
                self.assertEqual(learner.get(f'/receipts/{press_id}'), (200, packet['receipt']))
