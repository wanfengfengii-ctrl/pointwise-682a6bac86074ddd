from tests.harness import TheatreCase, cue_window, example


class ArchiveTests(TheatreCase):
    def test_close_waits_for_receipt(self):
        self.open_show(self.release())
        self.order()
        self.tick(1)
        missing = self.close_show(status=202)
        self.assertEqual(missing, {'status': 'incomplete', 'missing': ['入场'],
                                   'missing_slots': [1], 'book_id': None})
        self.tick(2)
        self.device_receipt()
        self.assertEqual(self.close_show(status=202), missing)
        received = self.reconcile()['receipt']
        closed = self.close_show()
        self.assertEqual(closed['status'], 'sealed')
        self.assertEqual(closed['missing'], [])
        self.assertEqual(self.read_book(closed['book_id'])['entries'][0]['receipt'], received)

    def test_undispatched_cue_is_missing(self):
        self.open_show(self.release(example('program')['cues']))
        self.order()
        self.tick(1)
        self.tick(2)
        self.reconcile()
        outcome = self.close_show(status=202)
        self.assertEqual(outcome['missing'], ['候场'])
        self.assertEqual(outcome['missing_slots'], [2])
        self.assertIsNone(outcome['book_id'])
        self.order(order='waiting', cue='候场')
        self.tick(3)
        self.tick(4)
        self.reconcile(order='waiting')
        self.assertEqual([entry['cue_id'] for entry in self.read_book(self.close_show()['book_id'])['entries']],
                         ['入场', '候场'])

    def test_unknown_show(self):
        self.close_show(show='absent', status=404)

    def test_book_read_back(self):
        release = self.release()
        self.open_show(release)
        self.order()
        self.tick(1)
        self.tick(2)
        original = self.reconcile()['receipt']
        closed = self.close_show()
        self.assertEqual(self.close_show(), closed)
        snapshot = self.read_book(closed['book_id'])
        self.assertEqual(snapshot['book_id'], closed['book_id'])
        self.assertEqual(snapshot['release_id'], release['release_id'])
        self.assertEqual(snapshot['codebook_id'], release['codebook_id'])
        self.assertEqual(snapshot['preview_id'], release['preview_id'])
        self.assertEqual(snapshot['entries'], [{'slot_id': 1, 'cue_id': '入場'.replace('場', '场'),
                                                'code': 'SL', 'window': {'start': 1, 'end': 2},
                                                'start_beat': 1, 'end_beat': 2, 'receipt': original}])
        self.assertEqual(original['beats'], [{'beat': 1, 'vibration': 'S'}, {'beat': 2, 'vibration': 'L'}])
        self.restart_device()
        self.restart_console()
        self.assertEqual(self.read_book(closed['book_id']), snapshot)
        self.assertEqual(self.close_show(), closed)

    def test_book_identity_across_shows(self):
        first_release = self.release()
        second_release = self.release([cue_window('散场', 2, 3)])
        self.open_show(first_release, show='matinee')
        self.order(show='matinee')
        self.tick(1, 'matinee')
        self.tick(2, 'matinee')
        self.reconcile(show='matinee')
        first_id = self.close_show(show='matinee')['book_id']
        first = self.read_book(first_id)
        self.open_show(second_release)
        self.order(order='exit', cue='散场')
        for beat in (1, 2, 3):
            self.tick(beat)
        self.reconcile(order='exit')
        second_id = self.close_show()['book_id']
        second = self.read_book(second_id)
        self.assertNotEqual(first_id, second_id)
        self.assertEqual((first['show_id'], second['show_id']), ('matinee', 'evening'))
        self.assertEqual((first['release_id'], second['release_id']),
                         (first_release['release_id'], second_release['release_id']))
        self.assertEqual(first['entries'][0]['receipt']['beats'],
                         [{'beat': 1, 'vibration': 'S'}, {'beat': 2, 'vibration': 'L'}])
        self.assertEqual(second['entries'][0]['receipt']['beats'],
                         [{'beat': 2, 'vibration': 'L'}, {'beat': 3, 'vibration': 'S'}])
        self.restart_console()
        self.assertEqual(self.read_book(first_id), first)
        self.assertEqual(self.read_book(second_id), second)
        self.read_book(999, status=404)
