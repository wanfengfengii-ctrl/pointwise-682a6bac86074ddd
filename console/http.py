import argparse
from contextlib import closing
from dataclasses import asdict
from http.server import ThreadingHTTPServer

from archive.lookup import UnknownBook, load_sealed_book
from archive.sealing import close_show
from codebook.catalog import finalize_codebook
from codebook.model import CodebookDraft, CodeEntry
from codebook.validation import InvalidCodebook
from console.dispatch import DispatchConflict, confirm_order_handoff, load_order, submit_fixed_order
from console.pilot import PilotConflict, load_pilot_show
from console.pilot_reconciliation import PilotReceiptConflict, close_pilot_show, reconcile_pilot_order
from console.pilot_service import DeviceUnavailable, handle_finish_transfer, open_pilot_show
from console.reconciliation import ReceiptConflict, UnknownOrder, reconcile_fixed_order
from console.shows import ShowConflict, UnknownRelease, UnknownShow, confirm_installation, open_show
from console.storage import console_transaction, initialize_console_database, open_console_database
from program.planning import UnknownCodebook, UnplaceableCue, create_preview, encode_plan
from program.releases import UnknownPreview, encode_release_snapshot, freeze_release, load_release
from transport import ApiError, JsonHandler, TransportError, api_path, identifier, loopback_address
from transport import positive_integer, request_json


class DeviceClient:
    def __init__(self, base_url: str):
        loopback_address(base_url)
        self.base_url = base_url

    def _call(self, method, path, body=None):
        try:
            return request_json(self.base_url, method, path, body)
        except TransportError:
            return None, None

    def install(self, show_id, device_id, release):
        body = {'device_id': device_id, 'release': encode_release_snapshot(release)}
        status, result = self._call('POST', api_path('device', 'shows', show_id, 'install'), body)
        return result if status == 200 else None

    def submit_fixed_order(self, show_id, order):
        status, result = self._call('POST', api_path('device', 'shows', show_id, 'orders'), order)
        if status == 409:
            raise DispatchConflict(result.get('message', 'device rejected fixed order'))
        return result if status == 200 else None

    def fetch_first_receipt(self, show_id, order_id):
        status, result = self._call('GET', api_path('device', 'shows', show_id, 'receipts', order_id))
        return result if status == 200 else None

    def register_pilot(self, show_id, packet):
        status, result = self._call('POST', api_path('device', 'shows', show_id,
                                                     'pilot-registration'), packet)
        return result if status == 200 else None

    def prepare_transfer(self, show_id, transfer_id):
        return self._transfer_phase(show_id, transfer_id, 'prepare')

    def arm_transfer(self, show_id, transfer_id):
        return self._transfer_phase(show_id, transfer_id, 'arm')

    def commit_transfer(self, show_id, transfer_id):
        return self._transfer_phase(show_id, transfer_id, 'commit')

    def _transfer_phase(self, show_id, transfer_id, phase):
        path = api_path('device', 'shows', show_id, 'transfer-verify')
        status, result = self._call('POST', path, {'transfer_id': transfer_id, 'phase': phase})
        return result if status == 200 else None

    def pilot_status(self, show_id):
        status, result = self._call('GET', api_path('device', 'shows', show_id, 'pilot'))
        return result if status == 200 else None


class ConsoleRequestHandler(JsonHandler):
    def route(self, method, segments, body):
        try:
            with closing(open_console_database(self.server.database_path)) as db:
                return self._route_console(db, method, segments, body)
        except InvalidCodebook as error:
            raise ApiError(422, 'invalid_codebook', str(error), cue_id=error.cue_id) from error
        except UnplaceableCue as error:
            raise ApiError(422, 'unplaceable_cue', str(error), cue_id=error.cue_id,
                           position=error.position) from error
        except UnknownCodebook as error:
            raise ApiError(422, 'unknown_codebook', str(error)) from error
        except (UnknownBook, UnknownOrder, UnknownPreview, UnknownRelease, UnknownShow) as error:
            raise ApiError(404, 'not_found', str(error)) from error
        except (DispatchConflict, PilotConflict, PilotReceiptConflict, ReceiptConflict,
                ShowConflict) as error:
            raise ApiError(409, 'conflict', str(error)) from error
        except DeviceUnavailable as error:
            raise ApiError(502, 'device_unreachable', str(error)) from error

    def _route_console(self, db, method, segments, body):
        if method == 'GET' and len(segments) == 2 and segments[0] == 'books':
            try:
                book_id = int(segments[1])
                positive_integer(book_id, 'book_id')
            except (ValueError, ApiError) as error:
                raise UnknownBook('unknown book') from error
            return 200, load_sealed_book(db, book_id)

        if method == 'POST':
            if segments == ('codebooks',):
                return self._finalize(db, body)
            if segments == ('previews',):
                with console_transaction(db):
                    preview = create_preview(db, positive_integer(body.get('codebook_id'), 'codebook_id'),
                                             body.get('cues'))
                plan = encode_plan(preview.codebook, preview.cues)
                return 201, {'preview_id': preview.preview_id, **plan}
            if segments == ('releases',):
                with console_transaction(db):
                    release = freeze_release(db, positive_integer(body.get('preview_id'), 'preview_id'))
                return 201, encode_release_snapshot(release)
            if segments == ('shows',):
                return self._open_show(db, body)
            if len(segments) == 3 and segments[0] == 'shows':
                show_id = identifier(segments[1], 'show_id')
                if segments[2] == 'cues':
                    return self._submit_order(db, show_id, body)
                if segments[2] == 'finish-transfer':
                    return self._finish_transfer(db, show_id, body)
                if segments[2] == 'reconcile':
                    return self._reconcile(db, show_id, body)
                if segments[2] == 'close':
                    return self._close(db, show_id)
        return super().route(method, segments, body)

    def _finalize(self, db, body):
        raw_entries = body.get('entries')
        if not isinstance(raw_entries, list) or any(not isinstance(row, dict) for row in raw_entries):
            raise InvalidCodebook('entries must be a list of cue objects')
        entries = tuple(CodeEntry(row.get('cue_id'), row.get('code')) for row in raw_entries)
        with console_transaction(db):
            codebook = finalize_codebook(db, CodebookDraft(entries))
        return 201, asdict(codebook)

    def _open_show(self, db, body):
        show_id = identifier(body['show_id'], 'show_id') if 'show_id' in body else None
        release_id = positive_integer(body.get('release_id'), 'release_id')
        device_id = identifier(body.get('device_id'), 'device_id')
        if 'finish_device_id' in body:
            return self._open_pilot_show(db, body, show_id, release_id, device_id)
        with console_transaction(db):
            show = open_show(db, show_id, release_id, device_id)
        if show.installation is None:
            release = load_release(db, show.release_id)
            proof = self.server.device.install(show.show_id, show.device_id, release)
            with console_transaction(db):
                show = confirm_installation(db, show.show_id, proof)
        status = 200 if show.installation is not None else 202
        return status, asdict(show) | {'status': show.status}

    def _open_pilot_show(self, db, body, show_id, release_id, device_id):
        finish_device_id = identifier(body.get('finish_device_id'), 'finish_device_id')
        slot_id = positive_integer(body.get('slot_id'), 'slot_id')
        order_id = identifier(body.get('order_id'), 'order_id')
        show, installed = open_pilot_show(db, self.server, show_id, release_id, slot_id,
                                          order_id, device_id, finish_device_id)
        status = 200 if installed else 202
        return status, asdict(show) | {'status': show.status}

    def _finish_transfer(self, db, show_id, body):
        transfer_id = body.get('transfer_id')
        if not isinstance(transfer_id, str) or not transfer_id.strip():
            raise ApiError(400, 'invalid_field', 'transfer_id must be a nonempty string')
        device_id = None
        if 'device_id' in body and body['device_id'] is not None:
            device_id = identifier(body['device_id'], 'device_id')
        return handle_finish_transfer(db, self.server, show_id, transfer_id, device_id)

    def _reconcile(self, db, show_id, body):
        order_id = identifier(body.get('order_id'), 'order_id')
        pilot = load_pilot_show(db, show_id)
        if pilot is not None:
            if pilot.order_id != order_id:
                raise UnknownOrder('unknown order')
            receipt = reconcile_pilot_order(db, self.server, show_id, order_id)
            if receipt is None:
                return 200, {'status': 'pending', 'order_id': order_id}
            return 200, {'status': 'received', 'receipt': receipt.evidence}
        receipt = reconcile_fixed_order(db, show_id, order_id,
                                        self.server.device.fetch_first_receipt)
        if receipt is None:
            return 202, {'status': 'pending', 'order_id': order_id}
        return 200, {'status': 'received', 'receipt': receipt.evidence}

    def _close(self, db, show_id):
        from console.shows import load_show

        load_show(db, show_id)  # raises UnknownShow (404) before pilot branching
        pilot = load_pilot_show(db, show_id)
        if pilot is not None:
            result = close_pilot_show(db, self.server, show_id)
            return 200, asdict(result)
        result = close_show(db, show_id)
        return (200 if result.book_id is not None else 202), asdict(result)

    def _submit_order(self, db, show_id, body):
        from console.shows import load_show

        if load_pilot_show(db, show_id) is not None:
            raise ApiError(409, 'conflict', 'pilot shows do not accept ordinary fixed orders')
        order_id = identifier(body.get('order_id'), 'order_id')
        cue_id = identifier(body.get('cue_id'), 'cue_id')
        slot_id = positive_integer(body['slot_id'], 'slot_id') if 'slot_id' in body else None
        with console_transaction(db):
            order = submit_fixed_order(db, show_id, order_id, cue_id, slot_id)
            show = load_show(db, show_id)
        packet = order.for_device(show.release_id)
        if not order.handed_off:
            proof = self.server.device.submit_fixed_order(show_id, packet)
            if (proof is not None and type(proof.get('release_id')) is int
                    and type(proof.get('slot_id')) is int
                    and proof == packet | {'show_id': show_id, 'status': 'accepted'}):
                with console_transaction(db):
                    order = confirm_order_handoff(db, order)
            else:
                order = load_order(db, show_id, order_id)
        status = 'accepted' if order.handed_off else 'pending_dispatch'
        return (200 if order.handed_off else 202), packet | {'show_id': show_id, 'status': status}


def serve_console(database_path, device_url, port=8765, device_urls=None):
    device = DeviceClient(device_url)
    pilot_devices = {}
    if device_urls:
        for pad_id, url in device_urls.items():
            pilot_devices[identifier(pad_id, 'device_id')] = DeviceClient(url)
    with closing(open_console_database(database_path)) as db:
        initialize_console_database(db)
    server = ThreadingHTTPServer(('127.0.0.1', port), ConsoleRequestHandler)
    server.database_path = database_path
    server.device = device
    server.pilot_devices = pilot_devices
    return server


def main():
    parser = argparse.ArgumentParser(description='Fixed haptic cue console')
    parser.add_argument('--db', required=True)
    parser.add_argument('--device-url', default='http://127.0.0.1:8766')
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    with serve_console(args.db, args.device_url, args.port) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()
