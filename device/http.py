import argparse
from contextlib import closing
from dataclasses import asdict
from http.server import ThreadingHTTPServer

from device.clock import TickConflict, accept_fixed_order, advance_tick
from device.install import InstallationConflict, UnknownInstallation, install_release
from device.pilot import (PendingBeat, PilotConflict, arm_transfer, commit_transfer, pilot_status,
                          prepare_transfer, register_pilot)
from device.receipts import find_first_receipt
from device.storage import initialize_device_database, open_device_database
from program.releases import decode_release_snapshot
from transport import ApiError, JsonHandler, identifier, positive_integer


class DeviceRequestHandler(JsonHandler):
    def route(self, method, segments, body):
        if len(segments) < 4 or segments[:2] != ('device', 'shows'):
            return super().route(method, segments, body)
        show_id = identifier(segments[2], 'show_id')
        action = segments[3:]
        try:
            with closing(open_device_database(self.server.database_path)) as db:
                if method == 'POST' and action == ('install',):
                    return 200, asdict(self._install(db, show_id, body))
                if method == 'POST' and action == ('orders',):
                    release_id = positive_integer(body.get('release_id'), 'release_id')
                    order_id = identifier(body.get('order_id'), 'order_id')
                    cue_id = identifier(body.get('cue_id'), 'cue_id')
                    slot_id = positive_integer(body.get('slot_id'), 'slot_id')
                    return 200, accept_fixed_order(db, show_id, release_id, order_id, cue_id, slot_id)
                if method == 'POST' and action == ('pilot-registration',):
                    return 200, self._register_pilot(db, show_id, body)
                if method == 'POST' and action == ('transfer-verify',):
                    return 200, self._transfer_verify(db, show_id, body)
                if method == 'POST' and action == ('ticks',):
                    beat = positive_integer(body.get('beat'), 'beat')
                    try:
                        return 200, asdict(advance_tick(db, show_id, beat))
                    except PendingBeat as error:
                        return 202, {'status': 'pending', 'beat': beat, 'message': str(error)}
                if method == 'GET' and action == ('pilot',):
                    return 200, pilot_status(db, show_id)
                if method == 'GET' and len(action) == 2 and action[0] == 'receipts':
                    order_id = identifier(action[1], 'order_id')
                    receipt = find_first_receipt(db, show_id, order_id)
                    if receipt is None:
                        raise ApiError(404, 'receipt_not_found', 'there is no first receipt for this order')
                    return 200, asdict(receipt)
        except (InstallationConflict, TickConflict, PilotConflict) as error:
            raise ApiError(409, 'conflict', str(error)) from error
        except UnknownInstallation as error:
            raise ApiError(404, 'not_installed', str(error)) from error
        return super().route(method, segments, body)

    def _register_pilot(self, db, show_id, body):
        release_id = positive_integer(body.get('release_id'), 'release_id')
        order_id = identifier(body.get('order_id'), 'order_id')
        cue_id = identifier(body.get('cue_id'), 'cue_id')
        slot_id = positive_integer(body.get('slot_id'), 'slot_id')
        role = identifier(body.get('role'), 'role')
        return register_pilot(db, show_id, release_id, order_id, cue_id, slot_id, role)

    def _transfer_verify(self, db, show_id, body):
        transfer_id = identifier(body.get('transfer_id'), 'transfer_id')
        phase = body.get('phase', 'prepare')
        if phase == 'prepare':
            return prepare_transfer(db, show_id, transfer_id)
        if phase == 'arm':
            return arm_transfer(db, show_id, transfer_id)
        if phase == 'commit':
            return commit_transfer(db, show_id, transfer_id)
        raise ApiError(400, 'invalid_field', 'phase must be prepare, arm or commit')

    def _install(self, db, show_id, body):
        device_id = identifier(body.get('device_id'), 'device_id')
        if device_id != self.server.device_id:
            raise InstallationConflict('release was addressed to another device')
        try:
            release = decode_release_snapshot(body['release'])
            return install_release(db, show_id, device_id, release)
        except InstallationConflict:
            raise
        except (KeyError, TypeError, ValueError) as error:
            raise ApiError(422, 'invalid_release_snapshot', 'invalid frozen release snapshot') from error


def serve_device(database_path, port=8766, device_id='pad-1'):
    device_id = identifier(device_id, 'device_id')
    with closing(open_device_database(database_path)) as db:
        initialize_device_database(db)
    server = ThreadingHTTPServer(('127.0.0.1', port), DeviceRequestHandler)
    server.database_path = database_path
    server.device_id = device_id
    return server


def main():
    parser = argparse.ArgumentParser(description='Fixed haptic cue device')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--device-id', default='pad-1')
    args = parser.parse_args()
    with serve_device(args.db, args.port, args.device_id) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()
