from plates.edition import freeze, get_edition, parse_layout
from plates.layout import Cell, InvalidLayout
from plates.templates import get_template, save_template
from tests.support import WorkshopCase, daily_layout


class PlateTests(WorkshopCase):
    def test_two_layers(self):
        data = daily_layout()
        data['layers']['red'] += [[1, 0], [0, 0]]
        data['layers']['blue'] += [[0, 1]]
        frozen = freeze(self.db, *parse_layout(data))
        found = get_edition(self.db, frozen.edition_id)
        self.assertEqual(found, frozen)
        self.assertEqual({layer.code: layer.cells for layer in found.layers}, {
            'blue': (Cell(0, 0), Cell(0, 1)), 'red': (Cell(0, 0), Cell(1, 0)),
        })
        self.assertEqual(found.payload()['marks'], [{'cell': [0, 0], 'code': '梨'}, {'cell': [2, 2], 'code': '月'}])

    def test_out_of_bounds(self):
        data = daily_layout()
        draft = save_template(self.db, '课堂', *parse_layout(data))
        first = freeze(self.db, draft.frame, draft.layers, draft.marks)
        data['layers']['red'] = [[3, 0]]
        save_template(self.db, '课堂', *parse_layout(data))
        invalid = get_template(self.db, '课堂')
        with self.assertRaisesRegex(InvalidLayout, '超出纸框'):
            freeze(self.db, invalid.frame, invalid.layers, invalid.marks)
        self.assertEqual(self.db.execute('SELECT count(*) FROM editions').fetchone()[0], 1)
        self.assertEqual(get_edition(self.db, first.edition_id), first)
        self.assertEqual(invalid.payload()['layers']['red'], [[3, 0]])

        data['layers']['red'] = [[1, 2]]
        corrected = save_template(self.db, '课堂', *parse_layout(data))
        second = freeze(self.db, corrected.frame, corrected.layers, corrected.marks)
        self.assertNotEqual(first.edition_id, second.edition_id)
        self.assertEqual(second.payload()['layers']['red'], [[1, 2]])
        self.assertEqual(get_edition(self.db, first.edition_id).payload()['layers']['red'], [[0, 0]])

    def test_mark_bounds(self):
        for bad_mark in ({'cell': [0, 3], 'code': '梨'}, {'cell': [0, 0], 'code': ''}):
            with self.subTest(bad_mark=bad_mark):
                data = daily_layout()
                data['marks'] = [bad_mark]
                with self.assertRaises(InvalidLayout):
                    freeze(self.db, *parse_layout(data))
        self.assertEqual(self.db.execute('SELECT count(*) FROM editions').fetchone()[0], 0)
