import sys
import unittest
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from console.http import serve_console
from device.http import serve_device
from tests.harness import running, scenario
from transport import ApiError, JsonHandler, TransportError, api_path, request_json


PADS = ('pad-1', 'pad-2')
SHOW = 'entrance'
ORDER = 'cue-1'
TRANSFER = 'finish-1'
PREFIX = [{'beat': 1, 'vibration': 'S'}]
COMPLETE = PREFIX + [{'beat': 2, 'vibration': 'L'}]


class RelayHandler(JsonHandler):
    def route(self, method, segments, body):
        relay = self.server.relay
        path = api_path(*segments)
        with relay.lock:
            target = relay.device_url
            key = (method, path)
            drop = key in relay.drop_replies
            relay.drop_replies.discard(key)
        if target is None:
            raise ApiError(503, 'fixture_offline', 'the relay has no destination')
        try:
            reply = request_json(target, method, path, body if method == 'POST' else None)
        except TransportError as error:
            raise ApiError(502, 'fixture_unreachable', str(error)) from error
        if drop:
            with relay.lock:
                relay.last_discard = reply
            return None
        return reply


class Relay:
    def __init__(self, stack):
        self.lock = Lock()
        self.drop_replies = set()
        self.last_discard = None
        self.device_url = None
        server = ThreadingHTTPServer(('127.0.0.1', 0), RelayHandler)
        server.relay = self
        self.url = stack.enter_context(running(server))

    def target(self, url):
        with self.lock:
            self.device_url = url

    def discard_reply(self, *path):
        with self.lock:
            self.drop_replies.add(('POST', api_path(*path)))


class PadsCase(unittest.TestCase):
    pilot = False

    def setUp(self):
        self.stack = self.enterContext(ExitStack())
        self.root = Path(self.stack.enter_context(TemporaryDirectory(prefix='two-pads-')))
        self.links = {pad: Relay(self.stack) for pad in PADS}
        self.pad_servers = {pad: self.stack.enter_context(ExitStack()) for pad in PADS}
        self.pad_urls = {}
        self.console_link = Relay(self.stack)
        self.console_server = self.stack.enter_context(ExitStack())
        for pad in PADS:
            self.restart_pad(pad)
        self.restart_console()

    def restart_pad(self, pad):
        bucket = self.pad_servers[pad]
        self.links[pad].target(None)
        bucket.close()
        url = bucket.enter_context(running(serve_device(self.root / (pad + '.sqlite'),
                                                       port=0, device_id=pad)))
        self.pad_urls[pad] = url
        self.links[pad].target(url)

    def stop_console(self):
        self.console_link.target(None)
        self.console_server.close()

    def restart_console(self):
        self.stop_console()
        urls = {pad: link.url for pad, link in self.links.items()}
        options = {'device_urls': urls} if self.pilot else {}
        server = serve_console(self.root / 'console.sqlite', urls[PADS[0]], port=0, **options)
        self.console_url = self.console_server.enter_context(running(server))
        self.console_link.target(self.console_url)

    def call(self, url, path, body=None, status=200):
        code, result = request_json(url, 'GET' if body is None else 'POST', api_path(*path), body)
        self.assertEqual(code, status, result)
        return result

    def console(self, path, body=None, status=200):
        return self.call(self.console_url, path, body, status)

    def pad(self, pad, action, body=None, status=200):
        return self.call(self.pad_urls[pad], ('device', 'shows', SHOW, *action), body, status)

    def freeze(self):
        book = self.console(('codebooks',), {'entries': [{'cue_id': 'A', 'code': 'SL'}]}, 201)
        plan = self.console(('previews',), {'codebook_id': book['codebook_id'], 'cues': [
            {'cue_id': 'A', 'window': {'start': 1, 'end': 2}}
        ]}, 201)
        return self.console(('releases',), {'preview_id': plan['preview_id']}, 201)

    def tick(self, pad, beat, vibration):
        result = self.pad(pad, ('ticks',), {'beat': beat})
        self.assertEqual(result['output']['beat'], beat)
        self.assertEqual(result['output']['vibration'], vibration)
        self.assertEqual(result['output']['order_id'], ORDER if vibration else None)
        self.assertEqual(len(result['receipts']), int(beat == 2 and vibration == 'L'))
        return result


class BaselineCase(PadsCase):
    def test_independent_fixed_installations(self):
        release = self.freeze()
        packet = {'order_id': ORDER, 'cue_id': 'A', 'slot_id': 1,
                  'release_id': release['release_id']}
        outputs, receipts = {}, {}
        for pad in PADS:
            self.pad(pad, ('install',), {'device_id': pad, 'release': release})
            self.pad(pad, ('orders',), packet)
            outputs[pad] = [self.tick(pad, beat, symbol)['output']['vibration']
                            for beat, symbol in ((1, 'S'), (2, 'L'))]
            receipts[pad] = self.pad(pad, ('receipts', ORDER))['beats']
            self.assertEqual(receipts[pad], COMPLETE)
        scenario('fixed-pads', {'cue': 'SL', 'beats': [1, 2], 'pads': list(PADS)},
                 {pad: ['S', 'L'] for pad in PADS}, outputs,
                 {pad: COMPLETE for pad in PADS}, receipts,
                 ['device/http.py', 'device/clock.py', 'device/receipts.py'],
                 'Each ordinary installation emits both frozen beats and has its own receipt.')


class TransferCase(PadsCase):
    pilot = True

    def prepare(self):
        self.release = self.freeze()
        fields = {'show_id': SHOW, 'release_id': self.release['release_id'], 'slot_id': 1,
                  'order_id': ORDER, 'device_id': PADS[0], 'finish_device_id': PADS[1]}
        self.assertEqual(self.console(('shows',), fields)['status'], 'installed')
        self.console(('shows', SHOW, 'cues'), {'order_id': ORDER, 'cue_id': 'A'}, 409)
        for pad in PADS:
            self.tick(pad, 1, 'S')
            self.pad(pad, ('receipts', ORDER), status=404)

    def transfer(self, status=200, transfer_id=TRANSFER):
        return self.console(('shows', SHOW, 'finish-transfer'), {'transfer_id': transfer_id}, status)

    def incomplete(self):
        result = self.console(('shows', SHOW, 'reconcile'), {'order_id': ORDER})
        self.assertEqual(result['status'], 'pending')
        close = self.console(('shows', SHOW, 'close'), {})
        self.assertEqual(close['status'], 'incomplete')
        self.assertIn(1, close['missing_slots'])

    def sealed(self, winner, transfer_id):
        loser = PADS[1] if winner == PADS[0] else PADS[0]
        first = self.pad(winner, ('receipts', ORDER))
        self.pad(loser, ('receipts', ORDER), status=404)
        self.assertEqual(first['beats'], COMPLETE)
        received = self.console(('shows', SHOW, 'reconcile'), {'order_id': ORDER})
        self.assertEqual(received['status'], 'received')
        self.assertEqual(received['receipt'], first)
        result = self.console(('shows', SHOW, 'close'), {})
        self.assertEqual(result['status'], 'sealed')
        book_id = result['book_id']
        book = self.console(('books', book_id))
        self.assertEqual(book['release_id'], self.release['release_id'])
        pilot = book['pilot']
        self.assertEqual(pilot['slot_id'], 1)
        self.assertEqual(pilot['completion_device_id'], winner)
        self.assertEqual(pilot['transfer_id'], transfer_id)
        self.assertEqual(pilot['pads'], {winner: COMPLETE, loser: PREFIX})
        self.assertEqual(pilot['receipt'], first)
        self.restart_console()
        self.assertEqual(self.console(('shows', SHOW, 'close'), {})['book_id'], book_id)
        self.assertEqual(self.console(('books', book_id)), book)

    def test_source_finishes_first(self):
        self.prepare()
        self.tick(PADS[0], 2, 'L')
        self.transfer(409)
        self.incomplete()
        self.tick(PADS[1], 2, None)
        self.transfer(409)
        self.sealed(PADS[0], None)

    def test_destination_spends_beat_first(self):
        self.prepare()
        self.tick(PADS[1], 2, None)
        self.transfer(409)
        self.tick(PADS[0], 2, 'L')
        self.sealed(PADS[0], None)

    def test_handoff_after_lost_console_reply(self):
        self.prepare()
        path = ('shows', SHOW, 'finish-transfer')
        self.console_link.discard_reply(*path)
        with self.assertRaises(TransportError):
            request_json(self.console_link.url, 'POST', api_path(*path), {'transfer_id': TRANSFER})
        with self.console_link.lock:
            dropped = self.console_link.last_discard
        self.assertIsNotNone(dropped)
        self.assertEqual(dropped[0], 200, dropped[1])
        self.assertEqual(dropped[1]['status'], 'transferred')
        self.stop_console()
        for pad in PADS:
            self.restart_pad(pad)
        source = self.tick(PADS[0], 2, None)
        destination = self.tick(PADS[1], 2, 'L')
        self.assertEqual(self.tick(PADS[0], 2, None), source)
        self.assertEqual(self.tick(PADS[1], 2, 'L'), destination)
        self.restart_console()
        self.assertEqual(self.transfer(), dropped[1])
        self.transfer(409, 'other-finish')
        self.console(path, {'transfer_id': TRANSFER, 'device_id': PADS[0]}, 409)
        self.sealed(PADS[1], TRANSFER)

    def test_destination_link_cut(self):
        self.prepare()
        link = self.links[PADS[1]]
        link.target(None)
        try:
            self.transfer(202)
            status, reply = request_json(self.pad_urls[PADS[0]], 'POST',
                                         api_path('device', 'shows', SHOW, 'ticks'), {'beat': 2})
            self.assertIn(status, (200, 202), reply)
            if status == 200:
                self.assertEqual(reply['output']['vibration'], 'L')
            else:
                self.pad(PADS[0], ('ticks',), {'beat': 3}, 409)
        finally:
            link.target(self.pad_urls[PADS[1]])
        if status == 200:
            self.transfer(409)
            self.tick(PADS[1], 2, None)
            self.sealed(PADS[0], None)
        else:
            self.assertEqual(self.transfer()['status'], 'transferred')
            self.tick(PADS[0], 2, None)
            self.tick(PADS[1], 2, 'L')
            self.sealed(PADS[1], TRANSFER)


if __name__ == '__main__':
    suites = {(): BaselineCase, ('--transfer',): TransferCase}
    case = suites.get(tuple(sys.argv[1:]))
    if case is None:
        raise SystemExit('usage: python3 -B check_pads.py [--transfer]')
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(case)
    raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1)
