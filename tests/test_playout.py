from tests.harness import TheatreCase, cue_window, example, scenario
from transport import TransportError, api_path, request_json


class PlayoutTests(TheatreCase):
    def test_emit_fixed_cue(self):
        release = self.release()
        self.open_show(release)
        self.order()
        first = self.tick(example('raw_beats')['first_tick']['beat'])
        self.assertEqual(first['receipts'], [])
        self.assertEqual(first['output']['vibration'], 'S')
        self.device_receipt(status=404)
        pending = self.reconcile(status=202)
        self.assertEqual(pending, {'status': 'pending', 'order_id': 'entrance'})
        last = self.hold_tick().deliver()
        expected = [{'beat': 1, 'vibration': 'S'}, {'beat': 2, 'vibration': 'L'}]
        actual = [{'beat': item['output']['beat'], 'vibration': item['output']['vibration']}
                  for item in (first, last)]
        self.assertEqual(actual, expected)
        self.assertEqual(len(last['receipts']), 1)
        receipt = self.reconcile()['receipt']
        self.assertEqual(receipt, last['receipts'][0])
        self.assertEqual(receipt['beats'], expected)
        self.assertEqual(receipt['decoded_cue_id'], '入场')
        self.assertEqual(receipt['release_id'], release['release_id'])
        self.assertEqual(receipt['codebook_id'], release['codebook_id'])
        self.assertEqual(self.ticks_in_db(), [(1, 'S', 'entrance'), (2, 'L', 'entrance')])
        scenario('v4', {'cue': '入场', 'code': 'SL', 'slot': release['cues'][0]}, expected, actual,
                 {'beats': expected, 'decoded': '入场'},
                 {'beats': receipt['beats'], 'decoded': receipt['decoded_cue_id']},
                 ['device/clock.py', 'device/output.py', 'device/receipts.py', 'console/reconciliation.py'],
                 'The prefix S is not a cue. The frozen legend maps the complete two-beat SL to 入场.')

    def test_pending_install(self):
        release = self.release([cue_window('入场', 2, 3)])
        self.discard_reply('POST', 'device', 'shows', 'evening', 'install')
        pending = self.open_show(release, status=202)
        self.assertEqual((pending['status'], pending['installation']), ('pending_install', None))
        self.order(status=409)
        # The device committed its installation, although the console got no reply.
        quiet = self.tick(1)
        self.assertIsNone(quiet['output']['vibration'])
        status, proof = request_json(self.device_url, 'POST',
                                     api_path('device', 'shows', 'evening', 'install'),
                                     {'device_id': 'pad-1', 'release': release})
        self.assertEqual(status, 200)
        installed = self.open_show(release)
        self.assertEqual(installed['installation'], proof)
        self.assertEqual(self.tick(1), quiet)
        self.assertEqual(self.order()['status'], 'accepted')
        self.assertEqual(self.tick(2)['output']['vibration'], 'S')
        self.assertEqual(self.tick(3)['output']['vibration'], 'L')
        self.assertEqual(self.reconcile()['receipt']['order_id'], 'entrance')

    def test_dispatch_replay(self):
        self.open_show(self.release(example('program')['cues']))
        accepted = self.order()
        self.assertEqual(self.order(), accepted)
        self.order(cue='候场', status=409)
        self.order(order='other-entrance', status=409)
        self.tick(1)
        self.tick(2)
        self.assertEqual(self.order(), accepted)
        self.assertEqual(self.reconcile()['receipt']['cue_id'], '入场')

    def test_dispatch_lost_reply(self):
        self.open_show(self.release())
        self.discard_reply('POST', 'device', 'shows', 'evening', 'orders')
        self.assertEqual(self.order(status=202)['status'], 'pending_dispatch')
        self.assertEqual(self.tick(1)['output']['vibration'], 'S')
        self.assertEqual(self.order()['status'], 'accepted')
        self.tick(2)
        self.assertEqual(self.reconcile()['receipt']['cue_id'], '入场')

    def test_silent_tick(self):
        self.open_show(self.release([cue_window('入场', 2, 3)]))
        self.order()
        silent = self.tick(1)
        self.assertEqual(silent, {'output': {'show_id': 'evening', 'beat': 1,
                                             'order_id': None, 'vibration': None}, 'receipts': []})
        self.tick(2)
        result = self.tick(3)
        self.assertEqual(self.tick(1), silent)
        self.assertEqual(result['receipts'][0]['beats'], [{'beat': 2, 'vibration': 'S'},
                                                       {'beat': 3, 'vibration': 'L'}])
        self.assertEqual(self.ticks_in_db(), [(1, None, None), (2, 'S', 'entrance'), (3, 'L', 'entrance')])

    def test_jump_rejected(self):
        self.open_show(self.release())
        self.order()
        self.tick(1)
        self.tick(3, status=409)
        self.assertEqual(self.ticks_in_db(), [(1, 'S', 'entrance')])
        self.device_receipt(status=404)
        last = self.tick(2)
        self.assertEqual(last['output']['vibration'], 'L')
        self.assertEqual(len(last['receipts']), 1)
        self.assertEqual(self.ticks_in_db(), [(1, 'S', 'entrance'), (2, 'L', 'entrance')])

    def test_reconcile_lost_reply(self):
        self.open_show(self.release())
        self.order()
        first = self.tick(1)
        held = self.hold_tick()
        self.assertEqual(self.ticks_in_db(), [(1, 'S', 'entrance')])
        self.discard_reply('POST', 'device', 'shows', 'evening', 'ticks')
        with self.assertRaises(TransportError):
            held.deliver()
        real_receipt = self.device_receipt()
        self.restart_device()
        self.restart_console()
        self.assertEqual(self.tick(1), first)
        replayed = held.deliver()
        self.assertEqual(replayed['output']['vibration'], 'L')
        self.assertEqual(replayed['receipts'], [real_receipt])
        recovered = self.reconcile()
        self.assertEqual(recovered['receipt'], real_receipt)
        ledger = self.ticks_in_db()
        expected = [(1, 'S', 'entrance'), (2, 'L', 'entrance')]
        self.assertEqual(ledger, expected)
        self.restart_console()
        self.stop_device()
        self.assertEqual(self.reconcile(), recovered)
        self.assertEqual(self.ticks_in_db(), expected)
        witness = {'decoded': real_receipt['decoded_cue_id'], 'beats': recovered['receipt']['beats']}
        expected_witness = {'decoded': '入场', 'beats': [{'beat': 1, 'vibration': 'S'},
                                                        {'beat': 2, 'vibration': 'L'}]}
        self.assertEqual(witness, expected_witness)
        scenario('v6', {'first_beat': 1, 'lost_reply_at': 2, 'order_id': 'entrance'},
                 expected, ledger, expected_witness, witness,
                 ['device/clock.py', 'device/receipts.py', 'console/reconciliation.py'],
                 'A later replay of the same beat can only retrieve the committed L and the single SL receipt.')

    def test_foreign_receipt(self):
        release = self.release()
        for show in ('evening', 'matinee'):
            self.open_show(release, show=show)
            self.order(show=show)
            self.tick(1, show)
        self.discard_reply('POST', 'device', 'shows', 'evening', 'ticks')
        with self.assertRaises(TransportError):
            self.hold_tick().deliver()
        self.tick(2, 'matinee')
        a = self.device_receipt('evening')
        b = self.device_receipt('matinee')
        self.assertEqual(a | {'show_id': 'matinee'}, b)
        self.relay_receipt_from('evening', 'entrance', 'matinee')
        self.reconcile(status=409)
        incomplete = self.close_show(status=202)
        self.assertEqual(incomplete['missing'], ['入场'])
        self.assertIsNone(incomplete['book_id'])
        self.assertEqual(self.reconcile()['receipt'], a)
        self.assertEqual(self.reconcile()['receipt'], a)

    def test_unknown_order(self):
        self.open_show(self.release())
        self.reconcile(order='absent', status=404)

    def test_late_first_order_cannot_emit_suffix(self):
        self.open_show(self.release())
        self.assertIsNone(self.tick(1)['output']['vibration'])
        self.order(status=409)
        self.assertIsNone(self.tick(2)['output']['vibration'])
        self.device_receipt(status=404)
        self.assertEqual(self.ticks_in_db(), [(1, None, None), (2, None, None)])

    def test_repeated_cue_uses_frozen_slot_identity(self):
        rows = [cue_window('入场', 1, 2), cue_window('入场', 3, 4)]
        self.open_show(self.release(rows))
        self.order(status=409)
        self.order(slot_id=1)
        self.order(order='second', slot_id=2)
        for beat in range(1, 5):
            self.tick(beat)
        self.assertEqual(self.reconcile()['receipt']['slot_id'], 1)
        self.assertEqual(self.reconcile(order='second')['receipt']['slot_id'], 2)
        book = self.read_book(self.close_show()['book_id'])
        self.assertEqual([(entry['slot_id'], entry['cue_id']) for entry in book['entries']],
                         [(1, '入场'), (2, '入场')])
