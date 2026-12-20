"""Opt-in loopback appointment editor. The original pilot remains read-only on mobile."""
import argparse
import json
from pathlib import Path
from sqlite3 import Error as SQLiteError

from .p9_lab import RequestError
from .p9_ledger import DEVICES, MAX_EVENTS, SUBJECTS, _command
from .p9_pilot import (LOCAL, MODE, PREFIX, PilotHandler, TLSFixtureHTTP,
                       certificate_id, check_config)
from .p9_pilot_state import open_state

SCOPE = "reschedule-appointment-v1"
PHONE = DEVICES[1]


def editor_pins(pins, editor):
    if editor in pins.values():
        raise ValueError("editor requires its own certificate")
    return {DEVICES[0]: pins[DEVICES[0]], PHONE: editor}


def reschedule(ledger, body):
    day, phase = _command(body)
    if (body["subject"] != SUBJECTS[0] or phase != "rescheduled"
            or body["expected_revision"] == 0):
        raise RequestError(403, "appointment_reschedule_only")
    # The server handles one request at a time under the exclusive writer lease.
    # Check the original revision so an identical retry still reaches submit().
    previous = ledger.db.execute(
        "SELECT day_offset, phase FROM events WHERE subject=? AND revision=?",
        (body["subject"], body["expected_revision"])).fetchone()
    if previous and (previous["phase"] == "done" or previous["day_offset"] == day):
        raise RequestError(409, "appointment_not_editable")
    return ledger.submit(PHONE, body)


def editor_checkpoint(ledger, body):
    keys = set(body)
    if keys not in ({"epoch"}, {"epoch", "receipt_seq"}):
        raise RequestError(400, "invalid_checkpoint")
    target = body.get("receipt_seq")
    if "receipt_seq" in body and (type(target) is not int or not 1 <= target <= MAX_EVENTS):
        raise RequestError(400, "invalid_checkpoint")
    result = ledger.checkpoint(PHONE, body["epoch"])
    result.update(lineage=ledger.epoch, scope=SCOPE)
    if target is not None:
        # Single-threaded service, exclusive writer. Do not disclose withdrawn payloads
        # or a different device's event, even when the sequence numbers coincide.
        row = ledger.db.execute(
            """SELECT event_id FROM events WHERE device=? AND client_seq=? AND subject=?
               AND op='put' AND phase='rescheduled' AND day_offset IS NOT NULL""",
            (PHONE, target, SUBJECTS[0])).fetchone()
        result.update(receipt_seq=target, receipt_id=row[0] if row else None)
    return result


class EditorHandler(PilotHandler):
    def _device(self):
        if self.fixture_device == PHONE and self.path == PREFIX + "/events":
            if PHONE not in self.server.checked_devices:
                raise RequestError(409, "checkpoint_required")
            return PHONE
        return super()._device()

    def _ledger_result(self, ledger, route, path, raw, device):
        if device == PHONE and route == "/events":
            receipt = reschedule(ledger, self._json(raw))
            return (200 if receipt["replayed"] else 201), receipt
        if device == PHONE and route == "/checkpoint":
            result = editor_checkpoint(ledger, self._json(raw))
            self.server.checked_devices.add(device)
            return 200, result
        return super()._ledger_result(ledger, route, path, raw, device)


def serve(config, state, editor_cert):
    context, port, pins = check_config(config)
    pins = editor_pins(pins, certificate_id(editor_cert))
    with open_state(state) as ledger, TLSFixtureHTTP((LOCAL, port), EditorHandler) as service:
        service.context = context
        service.client_pins = pins
        service.checked_devices = set()
        service.pairing = None
        service.recoverable = True
        service.ledger = ledger
        service.lineage = ledger.epoch
        print(json.dumps(dict(ready="loopback-tls-pilot", host=LOCAL, port=service.server_port,
                              mode=MODE, scope=SCOPE, production_ready=False)), flush=True)
        service.serve_forever(poll_interval=.14)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for flag in ("--config", "--state", "--editor-cert"):
        cli.add_argument(flag, type=Path, required=True)
    try:
        serve(**vars(cli.parse_args()))
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, RuntimeError, SQLiteError):
        print('{"error":"editor_start_or_io_rejected","production_ready":false}')
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
