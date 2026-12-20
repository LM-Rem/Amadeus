"""Crash only this disposable editor process, on the first authenticated phone write."""
import os
import sys
from unittest.mock import patch

from amadeus import p9_editor


if __name__ == "__main__":
    mode = sys.argv.pop(1)
    if mode not in ("before", "after"):
        raise SystemExit(2)
    submit = p9_editor.reschedule

    def interrupt(ledger, body):
        if mode == "before":
            os._exit(71)
        submit(ledger, body)
        os._exit(72)

    with patch.object(p9_editor, "reschedule", interrupt):
        raise SystemExit(p9_editor.main())
