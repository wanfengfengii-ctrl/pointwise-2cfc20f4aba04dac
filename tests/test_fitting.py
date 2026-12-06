from fitting.observations import BackMarkReading, MarkReading
from fitting.placement import Orientation
from fitting.session import get_fit_record, read_marks
from plates.layout import Cell, InvalidLayout
from tests.support import WorkshopCase, ambiguous_layout
from workbench.choices import Choice
from workbench.confirmation import confirm
from workbench.view import preview, render_preview


class FittingTests(WorkshopCase):
    def test_unique_orientation(self):
        _, fit = self.setup_fit()
        self.assertEqual(fit.location.state, 'unique')
        self.assertEqual(fit.location.candidates, (Orientation.UPRIGHT,))
        current = preview(self.db, fit.fit_id, Choice(Cell(0, 0), 'red'))
        self.assertEqual(current.effect.paper_cell, Cell(0, 0))
        self.assertTrue(current.effect.inked)
        self.assertIn('纸面 (0, 0) · red · 着色', render_preview(current))

    def test_no_readings(self):
        _, fit = self.setup_fit(observe=False)
        choice = Choice(Cell(0, 2), 'blue')
        current = preview(self.db, fit.fit_id, choice)
        self.assertEqual(fit.location.state, 'waiting')
        self.assertEqual(current.choice, choice)
        self.assertIsNone(current.effect)
        self.assertIn('待定位', render_preview(current))
        self.assertIsNone(confirm(self.db, current.form).receipt)

    def test_same_shape(self):
        edition, fit = self.setup_fit(ambiguous_layout())
        fit = read_marks(self.db, fit.fit_id, MarkReading(Cell(2, 2), '梅'))
        self.assertEqual([mark.cell for mark in edition.marks], [Cell(0, 0), Cell(2, 2)])
        self.assertEqual(fit.location.state, 'ambiguous')
        self.assertEqual(fit.location.candidates, (Orientation.UPRIGHT, Orientation.HALF_TURN))
        self.assertEqual(len(fit.readings), 2)

    def test_half_turn(self):
        _, fit = self.setup_fit(ambiguous_layout())
        fit = read_marks(self.db, fit.fit_id, BackMarkReading(Orientation.HALF_TURN))
        self.assertEqual(fit.location.candidates, (Orientation.HALF_TURN,))
        current = preview(self.db, fit.fit_id, Choice(Cell(0, 0), 'red'))
        self.assertEqual(current.effect.paper_cell, Cell(2, 2))
        self.assertIn('纸面 (2, 2) · red · 着色', render_preview(current))

    def test_ambiguous_corner(self):
        _, fit = self.setup_fit(ambiguous_layout())
        for layer in ('red', 'blue'):
            with self.subTest(layer=layer):
                current = preview(self.db, fit.fit_id, Choice(Cell(0, 0), layer))
                self.assertEqual(current.state, 'pending')
                self.assertIsNone(current.effect)
                self.assertNotIn('id="paper-effect"', render_preview(current))
                self.assertIsNone(confirm(self.db, current.form).receipt)
        self.assertEqual(self.db.execute('SELECT count(*) FROM impressions').fetchone()[0], 0)

    def test_conflicting_mark(self):
        _, fit = self.setup_fit()
        original = MarkReading(Cell(0, 0), '梨')
        back = BackMarkReading(Orientation.HALF_TURN)
        observed = read_marks(self.db, fit.fit_id, back)
        self.assertEqual(observed.readings, (original, back))
        self.assertEqual(get_fit_record(self.db, fit.fit_id), observed)
        self.assertEqual(observed.location.state, 'conflict')
        self.assertEqual(observed.location.candidates, ())
        current = preview(self.db, fit.fit_id, Choice(Cell(0, 0), 'red'))
        self.assertIn('定位矛盾', render_preview(current))
        result = confirm(self.db, current.form)
        self.assertEqual(result.state, 'conflict')
        self.assertIsNone(result.receipt)
        self.assertEqual(self.db.execute('SELECT count(*) FROM impressions').fetchone()[0], 0)

    def test_invalid_reading_keeps_history(self):
        _, fit = self.setup_fit()
        for invalid in (MarkReading(Cell(0, 3), '梨'), MarkReading(Cell(0, 0), ''), BackMarkReading('sideways')):
            with self.subTest(invalid=invalid), self.assertRaises(InvalidLayout):
                read_marks(self.db, fit.fit_id, invalid)
        self.assertEqual(get_fit_record(self.db, fit.fit_id), fit)
