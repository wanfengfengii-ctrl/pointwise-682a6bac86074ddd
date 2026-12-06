from tests.harness import TheatreCase, cue_window, example, scenario


class ProgramTests(TheatreCase):
    def test_preview_frozen_codes(self):
        codes = example('codebook')
        rows = example('program')['cues']
        codebook = self.finalize(codes)
        preview = self.preview(codebook['codebook_id'], rows)
        expected = [['入场', 1, 2, 2], ['候场', 3, 4, 2]]
        actual = [[cue['cue_id'], cue['start_beat'], cue['end_beat'], cue['length']]
                  for cue in preview['cues']]
        self.assertEqual(actual, expected)
        release = self.freeze(preview['preview_id'])
        frozen = {'codebook_id': release['codebook_id'], 'codes': [cue['code'] for cue in release['cues']],
                  'windows': [cue['window'] for cue in release['cues']]}
        frozen_expected = {'codebook_id': codebook['codebook_id'], 'codes': ['SL', 'SS'],
                           'windows': [{'start': 1, 'end': 3}, {'start': 2, 'end': 5}]}
        self.assertEqual(frozen, frozen_expected)
        self.assertEqual(release['cues'], preview['cues'])
        scenario('v1', {'codebook': codes, 'cues': rows}, expected, actual, frozen_expected, frozen,
                 ['program/windows.py', 'program/planning.py', 'program/releases.py'],
                 'Hand-place two two-beat codes in order in closed windows [1,3] and [2,5].')

    def test_freeze_source(self):
        original = self.finalize()
        rows = example('program')['cues']
        preview = self.preview(original['codebook_id'], rows)
        newer = self.finalize({'entries': [{'cue_id': '入场', 'code': 'LS'},
                                          {'cue_id': '候场', 'code': 'LL'}]})
        frozen = self.freeze(preview['preview_id'])
        self.assertNotEqual(frozen['codebook_id'], newer['codebook_id'])
        self.assertEqual(frozen['codebook_id'], original['codebook_id'])
        self.assertEqual(frozen['entries'], original['entries'])
        self.assertEqual([(cue['code'], cue['start_beat'], cue['end_beat'], cue['window'])
                          for cue in frozen['cues']],
                         [('SL', 1, 2, {'start': 1, 'end': 3}), ('SS', 3, 4, {'start': 2, 'end': 5})])
        self.open_show(frozen)
        self.order()
        self.assertEqual(self.tick(1)['output']['vibration'], 'S')
        self.assertEqual(self.tick(2)['output']['vibration'], 'L')

    def test_unknown_preview(self):
        result = self.post(('releases',), {'preview_id': 999}, 404)
        self.assertNotIn('release_id', result)

    def test_prefix_collision(self):
        short = {'cue_id': '短', 'code': 'S'}
        long = {'cue_id': '长', 'code': 'SL'}
        for entries in ([short, long], [long, short]):
            with self.subTest(entries=entries):
                error = self.post(('codebooks',), {'entries': entries}, 422)
                self.assertEqual(error['error'], 'invalid_codebook')
                self.assertNotIn('codebook_id', error)
        self.post(('previews',), {'codebook_id': 1, 'cues': [cue_window('短', 1, 2)]}, 422)
        self.assertEqual(self.finalize()['codebook_id'], 1)

    def test_invalid_codes(self):
        invalid = [
            [], [{'cue_id': '入场', 'code': ''}], [{'cue_id': '入场', 'code': None}],
            [{'cue_id': '入场'}], [{'cue_id': '入场', 'code': 'SR'}],
            [{'cue_id': '入场', 'code': 'SL'}, {'cue_id': '候场', 'code': 'SL'}],
            [{'cue_id': '入场', 'code': 'SL'}, {'cue_id': '入场', 'code': 'SS'}],
            [{'code': 'SL'}],
        ]
        for entries in invalid:
            with self.subTest(entries=entries):
                result = self.post(('codebooks',), {'entries': entries}, 422)
                self.assertNotIn('codebook_id', result)
        self.assertEqual(self.finalize()['codebook_id'], 1)

    def test_window_exhausted(self):
        book = self.finalize()
        rows = [cue_window('入场', 1, 2), cue_window('候场', 1, 2)]
        failure = self.post(('previews',), {'codebook_id': book['codebook_id'], 'cues': rows}, 422)
        self.assertEqual((failure['cue_id'], failure['position']), ('候场', 2))
        self.assertNotIn('preview_id', failure)
        self.post(('releases',), {'preview_id': 1}, 404)
        valid = self.preview(book['codebook_id'], rows[:1])
        self.assertEqual(valid['cues'][0]['end_beat'], 2)
        self.assertEqual(valid['preview_id'], 1)

    def test_invalid_window(self):
        book = self.finalize()
        malformed = [None, {}, {'start': 1}, {'start': None, 'end': 4},
                     {'start': True, 'end': 4}, {'start': 1, 'end': 4.0},
                     {'start': 1, 'end': False}, {'start': -3, 'end': 0},
                     {'start': 4, 'end': 3}]
        for window in malformed:
            with self.subTest(window=window):
                rows = [cue_window('入场', 1, 2), {'cue_id': '候场', 'window': window},
                        cue_window('无此提示', 1, 10)]
                error = self.post(('previews',), {'codebook_id': book['codebook_id'], 'cues': rows}, 422)
                self.assertEqual((error['cue_id'], error['position']), ('候场', 2))
        unknown = self.post(('previews',), {'codebook_id': book['codebook_id'],
                            'cues': [cue_window('无此提示', 1, 2)]}, 422)
        self.assertEqual((unknown['cue_id'], unknown['position']), ('无此提示', 1))
        self.post(('releases',), {'preview_id': 1}, 404)
        clipped = self.preview(book['codebook_id'], [cue_window('入场', -3, 2)])
        self.assertEqual((clipped['cues'][0]['start_beat'], clipped['cues'][0]['end_beat']), (1, 2))
