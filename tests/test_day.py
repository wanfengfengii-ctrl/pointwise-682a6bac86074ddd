import unittest

from tests.harness import TheatreCase, cue_window, example, scenario


class DayTests(TheatreCase):
    def test_full_day(self):
        legend = example('codebook')
        rows = example('program')['cues']
        book = self.finalize(legend)
        preview = self.preview(book['codebook_id'], rows)
        release = self.freeze(preview['preview_id'])
        show = self.open_show(release)
        self.assertEqual(show['installation']['release_id'], release['release_id'])
        self.order()
        initially_missing = self.close_show(status=202)
        self.assertEqual(initially_missing['missing'], ['入场', '候场'])
        self.order(order='waiting', cue='候场')
        for beat in range(1, 5):
            self.tick(beat)
        # Reconcile in reverse order to check that the book follows the program.
        waiting = self.reconcile(order='waiting')['receipt']
        entrance = self.reconcile()['receipt']
        close = self.close_show()
        archived = self.read_book(close['book_id'])
        spans = [[cue['start_beat'], cue['end_beat']] for cue in release['cues']]
        actual = {'spans': spans, 'output': [[beat, vibration] for beat, vibration, _ in self.ticks_in_db()]}
        expected = {'spans': [[1, 2], [3, 4]], 'output': [[1, 'S'], [2, 'L'], [3, 'S'], [4, 'S']]}
        self.assertEqual(actual, expected)
        self.assertEqual([entry['receipt'] for entry in archived['entries']], [entrance, waiting])
        self.assertEqual(archived['codebook_id'], book['codebook_id'])
        self.assertEqual(archived['release_id'], release['release_id'])
        self.restart_console()
        read_back = self.read_book(close['book_id'])
        self.assertEqual(read_back, archived)
        observed = [[entry['receipt']['decoded_cue_id'],
                     [[part['beat'], part['vibration']] for part in entry['receipt']['beats']]]
                    for entry in read_back['entries']]
        expected_book = [['入场', [[1, 'S'], [2, 'L']]], ['候场', [[3, 'S'], [4, 'S']]]]
        self.assertEqual(observed, expected_book)
        scenario('v8', {'legend': legend, 'windows': rows}, expected, actual, expected_book, observed,
                 ['program/planning.py', 'device/clock.py', 'archive/sealing.py', 'archive/lookup.py'],
                 'The two earliest nonoverlapping spans and both receipt sequences are hand calculated.')

    def test_reinitialize_preserves_user_data(self):
        custom = {'entries': [{'cue_id': '遮光', 'code': 'LL'}, {'cue_id': '亮灯', 'code': 'LS'}]}
        original = self.finalize(custom)
        rows = [cue_window('遮光', 1, 2)]
        preview = self.preview(original['codebook_id'], rows)
        release = self.freeze(preview['preview_id'])
        show = self.open_show(release)
        order = self.order(cue='遮光', order='lights')
        first = self.tick(1)
        last = self.tick(2)
        receipt = self.reconcile(order='lights')
        closed = self.close_show()
        archived = self.read_book(closed['book_id'])
        self.restart_device()
        self.restart_console()
        self.restart_device()
        self.restart_console()
        self.assertEqual(self.open_show(release), show)
        self.assertEqual(self.order(cue='遮光', order='lights'), order)
        self.assertEqual(self.tick(1), first)
        self.assertEqual(self.tick(2), last)
        self.assertEqual(self.reconcile(order='lights'), receipt)
        self.assertEqual(self.close_show(), closed)
        self.assertEqual(self.read_book(closed['book_id']), archived)
        self.assertEqual(self.ticks_in_db(), [(1, 'L', 'lights'), (2, 'L', 'lights')])
        new_codebook = self.finalize()
        self.assertNotEqual(new_codebook['codebook_id'], original['codebook_id'])
        reused = self.preview(original['codebook_id'], rows)
        self.assertNotEqual(reused['preview_id'], preview['preview_id'])
        self.assertEqual(reused['entries'], original['entries'])
        frozen_again = self.freeze(preview['preview_id'])
        self.assertNotEqual(frozen_again['release_id'], release['release_id'])
        self.assertEqual(frozen_again['cues'], release['cues'])
        self.assertEqual(frozen_again['codebook_id'], original['codebook_id'])
        self.assertEqual(self.read_book(closed['book_id']), archived)


if __name__ == '__main__':
    unittest.main()
