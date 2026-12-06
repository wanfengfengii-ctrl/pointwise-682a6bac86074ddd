from console.pilot import (DESTINATION, PENDING, REJECTED, SOURCE, TRANSFERRED, PilotConflict,
                           create_pilot_show, load_transfer, pilot_packet, require_pilot_show,
                           save_transfer)
from console.shows import confirm_installation, load_show
from console.storage import console_transaction
from program.releases import load_release


class DeviceUnavailable(LookupError):
    pass


def _device(server, device_id):
    try:
        return server.pilot_devices[device_id]
    except (AttributeError, KeyError) as error:
        raise DeviceUnavailable(f'no registered address for device {device_id}') from error


def open_pilot_show(db, server, show_id: str | None, release_id: int,
                    slot_id: int, order_id: str, device_id: str,
                    finish_device_id: str):
    if device_id == finish_device_id:
        raise PilotConflict('the two pilot pads must use different device ids')
    with console_transaction(db):
        show = _pilot_show_row(db, show_id, release_id, slot_id, order_id,
                               device_id, finish_device_id)
        show_id = show.show_id
        pilot = require_pilot_show(db, show_id)

    release = load_release(db, release_id)
    proofs = {}
    for pad_id, role in ((pilot.source_device_id, SOURCE), (pilot.finish_device_id, DESTINATION)):
        proof = _device(server, pad_id).install(show_id, pad_id, release)
        if proof is None:
            continue
        proofs[pad_id] = proof
    with console_transaction(db):
        for pad_id, proof in proofs.items():
            confirm_installation(db, show_id, proof)
        show = load_show(db, show_id)

    if show.installation is None:
        return show, False

    for pad_id, role in ((pilot.source_device_id, SOURCE), (pilot.finish_device_id, DESTINATION)):
        packet = pilot_packet(pilot) | {'role': role}
        result = _device(server, pad_id).register_pilot(show_id, packet)
        if result is None:
            raise DeviceUnavailable(f'pad {pad_id} did not confirm the pilot registration')
    return show, True


def _pilot_show_row(db, show_id, release_id, slot_id, order_id, device_id, finish_device_id):
    from console.shows import open_show

    show = open_show(db, show_id, release_id, device_id)
    create_pilot_show(db, show.show_id, release_id, slot_id, order_id, device_id, finish_device_id)
    return show


def _pending(transfer_id):
    return 202, {'status': 'pending', 'transfer_id': transfer_id}


def handle_finish_transfer(db, server, show_id: str, transfer_id: str, device_id: str | None):
    with console_transaction(db):
        load_show(db, show_id)  # raises UnknownShow (404) before any pilot conflict (409)
        pilot = require_pilot_show(db, show_id)
        if device_id is not None and device_id != pilot.finish_device_id:
            raise PilotConflict('the receiving device does not match the registered destination')
        record = load_transfer(db, show_id)
        if record is not None and record['transfer_id'] != transfer_id:
            raise PilotConflict('another transfer id is already in progress for this show')
        if record is not None and record['state'] == REJECTED:
            raise PilotConflict('the finish transfer is already disqualified')
        if record is not None and record['state'] == TRANSFERRED:
            return 200, {'status': 'transferred', 'transfer_id': transfer_id}
        pads = (pilot.source_device_id, pilot.finish_device_id)

    # Phase 1: read-only checks on both pads. A conflict rejects without occupying any beat.
    prepared = {}
    for pad_id in pads:
        result = _device(server, pad_id).prepare_transfer(show_id, transfer_id)
        if result is None:
            with console_transaction(db):
                save_transfer(db, show_id, transfer_id, PENDING)
            return _pending(transfer_id)
        prepared[pad_id] = result

    for pad_id, result in prepared.items():
        if result.get('state') == REJECTED:
            with console_transaction(db):
                save_transfer(db, show_id, transfer_id, REJECTED)
            raise PilotConflict('a finish beat has already been committed on a pad')

    # Phase 2: arm both pads so their finish beat is parked while the handoff is finalized.
    armed = {}
    for pad_id in pads:
        result = _device(server, pad_id).arm_transfer(show_id, transfer_id)
        if result is None:
            with console_transaction(db):
                save_transfer(db, show_id, transfer_id, PENDING)
            return _pending(transfer_id)
        armed[pad_id] = result

    for pad_id, result in armed.items():
        if result.get('state') == REJECTED:
            with console_transaction(db):
                save_transfer(db, show_id, transfer_id, REJECTED)
            raise PilotConflict('a finish beat has already been committed on a pad')
        if result.get('state') != PENDING:
            with console_transaction(db):
                save_transfer(db, show_id, transfer_id, PENDING)
            return _pending(transfer_id)

    # Phase 3: commit the handoff, allowing the destination to vibrate the finish beat.
    for pad_id in pads:
        result = _device(server, pad_id).commit_transfer(show_id, transfer_id)
        if result is None or result.get('state') != TRANSFERRED:
            with console_transaction(db):
                save_transfer(db, show_id, transfer_id, PENDING)
            return _pending(transfer_id)

    with console_transaction(db):
        save_transfer(db, show_id, transfer_id, TRANSFERRED)
    return 200, {'status': 'transferred', 'transfer_id': transfer_id}
