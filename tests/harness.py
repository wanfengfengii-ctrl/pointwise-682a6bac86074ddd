import json
import sqlite3
import unittest
from contextlib import ExitStack, closing, contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Thread

from console.http import serve_console
from device.http import serve_device
from transport import ApiError, JsonHandler, TransportError, api_path, request_json


EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


def example(name):
    return json.loads((EXAMPLES / f'{name}.json').read_text(encoding='utf-8'))


def cue_window(cue_id, start, end):
    return {'cue_id': cue_id, 'window': {'start': start, 'end': end}}


def scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual,
             code_paths, oracle):
    event = {'case_id': case_id, 'input': inputs, 'expected': expected, 'actual': actual,
             'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
             'code_paths': code_paths, 'oracle': oracle}
    print('POINTWISE_SCENARIO ' + json.dumps(event, ensure_ascii=False, sort_keys=True), flush=True)


@contextmanager
def running(server):
    thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}'
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


class DeviceRelay(JsonHandler):
    def route(self, method, segments, body):
        original = api_path(*segments)
        method_key = (method, original)
        theatre = self.server.theatre
        with theatre.lock:
            target = theatre.replacements.pop(method_key, original)
            drop = method_key in theatre.drop_replies
            theatre.drop_replies.discard(method_key)
            device_url = theatre.device_url
        if device_url is None:
            raise ApiError(503, 'device_offline', 'device is offline')
        try:
            reply = request_json(device_url, method, target, body if method == 'POST' else None)
        except TransportError as error:
            raise ApiError(502, 'device_unreachable', str(error)) from error
        return None if drop else reply


class TheatreCase(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory(prefix='theatre-cues-')))
        self.console_db = root / 'console.sqlite'
        self.device_db = root / 'device.sqlite'
        self.device_server = self.enterContext(ExitStack())
        self.console_server = self.enterContext(ExitStack())
        self.lock = Lock()
        self.drop_replies = set()
        self.replacements = {}
        self.device_url = None
        relay = ThreadingHTTPServer(('127.0.0.1', 0), DeviceRelay)
        relay.theatre = self
        self.relay_url = self.enterContext(running(relay))
        self.restart_device()
        self.restart_console()

    def stop_device(self):
        with self.lock:
            self.device_url = None
        self.device_server.close()

    def restart_device(self):
        self.stop_device()
        origin = self.device_server.enter_context(running(serve_device(self.device_db, port=0)))
        with self.lock:
            self.device_url = origin

    def restart_console(self):
        self.console_server.close()
        server = serve_console(self.console_db, self.relay_url, port=0)
        self.console_url = self.console_server.enter_context(running(server))

    def discard_reply(self, method, *segments):
        with self.lock:
            self.drop_replies.add((method, api_path(*segments)))

    def relay_receipt_from(self, show, order, other_show):
        original = api_path('device', 'shows', show, 'receipts', order)
        other = api_path('device', 'shows', other_show, 'receipts', order)
        with self.lock:
            self.replacements[('GET', original)] = other

    def post(self, path, body, status=200):
        actual, result = request_json(self.console_url, 'POST', api_path(*path), body)
        self.assertEqual(actual, status, result)
        return result

    def read_book(self, book_id, status=200):
        actual, body = request_json(self.console_url, 'GET', api_path('books', book_id))
        self.assertEqual(actual, status, body)
        return body

    def finalize(self, body=None):
        return self.post(('codebooks',), example('codebook') if body is None else body, 201)

    def preview(self, codebook_id, cues):
        return self.post(('previews',), {'codebook_id': codebook_id, 'cues': cues}, 201)

    def freeze(self, preview_id):
        return self.post(('releases',), {'preview_id': preview_id}, 201)

    def release(self, cues=None):
        book = self.finalize()
        rows = [cue_window('入场', 1, 2)] if cues is None else cues
        return self.freeze(self.preview(book['codebook_id'], rows)['preview_id'])

    def open_show(self, release, show='evening', status=200):
        return self.post(('shows',), {'show_id': show, 'release_id': release['release_id'],
                                      'device_id': 'pad-1'}, status)

    def order(self, show='evening', order='entrance', cue='入场', status=200, slot_id=None):
        body = {'order_id': order, 'cue_id': cue}
        if slot_id is not None:
            body['slot_id'] = slot_id
        return self.post(('shows', show, 'cues'), body, status)

    def tick(self, beat, show='evening', status=200, via_relay=False):
        target = self.relay_url if via_relay else self.device_url
        actual, result = request_json(target, 'POST', api_path('device', 'shows', show, 'ticks'),
                                      {'beat': beat})
        self.assertEqual(actual, status, result)
        return result

    def hold_tick(self, show='evening', request=None):
        packet = example('raw_beats')['held_tick'] if request is None else dict(request)
        return HeldTick(self, show, packet['beat'])

    def device_receipt(self, show='evening', order='entrance', status=200):
        actual, result = request_json(self.device_url, 'GET',
                                      api_path('device', 'shows', show, 'receipts', order))
        self.assertEqual(actual, status, result)
        return result

    def reconcile(self, show='evening', order='entrance', status=200):
        return self.post(('shows', show, 'reconcile'), {'order_id': order}, status)

    def close_show(self, show='evening', status=200):
        return self.post(('shows', show, 'close'), {}, status)

    def ticks_in_db(self, show='evening'):
        uri = self.device_db.as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True)) as db:
            return db.execute('''
                SELECT beat, vibration, order_id FROM tick_outputs WHERE show_id = ? ORDER BY beat
            ''', (show,)).fetchall()


class HeldTick:
    def __init__(self, theatre, show, beat):
        self.theatre = theatre
        self.show = show
        self.beat = beat

    def deliver(self, status=200):
        return self.theatre.tick(self.beat, self.show, status=status, via_relay=True)
