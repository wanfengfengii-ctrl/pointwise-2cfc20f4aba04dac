from fitting.observations import BackMarkReading
from fitting.placement import Orientation
from fitting.session import get_fit_record, get_sample_fit, read_marks
from plates.edition import get_edition, parse_layout
from plates.layout import Cell
from plates.templates import get_template, save_template
from press.receipt import get_receipt
from tests.support import WorkshopCase, daily_layout
from workbench.choices import Choice
from workbench.confirmation import confirm
from workbench.samples import initialize_samples
from workbench.view import preview


class SampleTests(WorkshopCase):
    def test_seed_rerun(self):
        first = initialize_samples(self.db)
        edition = get_edition(self.db, first.daily_edition)
        edited = daily_layout()
        edited['layers']['red'] = [[1, 0]]
        draft = save_template(self.db, '日常两色样版', *parse_layout(edited))
        original = preview(self.db, first.daily_fit, Choice(Cell(0, 0), 'red'))
        receipt = confirm(self.db, original.form).receipt
        self.assertIsNotNone(receipt)
        observed = read_marks(self.db, first.ambiguous_fit, BackMarkReading(Orientation.HALF_TURN))
        self.assertEqual(initialize_samples(self.db), first)
        self.assertEqual(get_template(self.db, draft.name), draft)
        self.assertEqual(get_edition(self.db, first.daily_edition), edition)
        self.assertEqual(get_fit_record(self.db, first.ambiguous_fit), observed)
        self.assertEqual(get_receipt(self.db, receipt.press_id), receipt)
        self.assertEqual(confirm(self.db, original.form).receipt, receipt)
        self.assertEqual(self.db.execute('SELECT count(*) FROM impressions').fetchone()[0], 1)
        self.assertEqual(self.db.execute('SELECT count(*) FROM fits').fetchone()[0], 2)

    def test_seed_fills_missing_fit_from_existing_snapshot(self):
        first = initialize_samples(self.db)
        existing = get_edition(self.db, first.ambiguous_edition)
        edited = daily_layout()
        edited['marks'] = [{'cell': [1, 0], 'code': '新'}]
        draft = save_template(self.db, '同形定位教学版', *parse_layout(edited))
        with self.db:
            self.db.execute('DELETE FROM fit_readings WHERE fit_id = ?', (first.ambiguous_fit,))
            self.db.execute('DELETE FROM fits WHERE id = ?', (first.ambiguous_fit,))
        self.assertIsNone(get_sample_fit(self.db, 'ambiguous'))
        second = initialize_samples(self.db)
        trial = get_fit_record(self.db, second.ambiguous_fit)
        self.assertEqual(second.daily_fit, first.daily_fit)
        self.assertEqual(trial.edition_id, existing.edition_id)
        self.assertEqual(trial.location.state, 'ambiguous')
        self.assertEqual([reading.payload() for reading in trial.readings], [
            {'kind': 'mark', 'cell': [0, 0], 'code': '梅'},
            {'kind': 'mark', 'cell': [2, 2], 'code': '梅'},
        ])
        self.assertEqual(get_template(self.db, draft.name), draft)
        self.assertEqual(get_edition(self.db, second.ambiguous_edition), existing)
        self.assertEqual(self.db.execute('SELECT count(*) FROM fits').fetchone()[0], 2)
