"""Windows manage-launch retry using synthetic DPAPI archives and real Tk."""
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from amadeus import desktop
from amadeus.core import cli_store


def run():
    command = Path("Amadeus-Memory.cmd").read_text(encoding="ascii")
    args = re.search(r"-m amadeus\.desktop ([^\r\n]+)", command)[1].split()
    assert args == ["--manage", "--local", "--model", "gemma4:12b-it-q4_K_M"]
    real_window = desktop.Window
    real_root = desktop.tk.Tk
    opened = []

    def hidden():
        root = real_root()
        root.withdraw()
        return root

    def actual_window(root, session, style, **options):
        window = real_window(root, session, style, **options)
        opened.append(window)
        root.after(600, window.close)
        return window

    with TemporaryDirectory(prefix="amadeus-recovery-retry-test-") as tmp:
        path = Path(tmp) / "Amadeus" / "p1.sqlite3"
        with cli_store(path) as store:
            with store.db:
                store.db.execute("INSERT INTO turns(id,provider,question,answer,status) VALUES"
                                 "('fixture','ollama','合成存档','','done')")
            store.archive.export()
            delta = store.archive.root / "changes.sqlite3"
        path.rename(path.with_suffix(".retained"))
        held = delta.with_suffix(".held")
        delta.rename(held)
        with patch.dict(os.environ, LOCALAPPDATA=tmp), \
                patch.object(sys,"argv",["desktop",*args]), \
                patch.object(desktop.tk,"Tk",side_effect=hidden), \
                patch.object(desktop,"Window",side_effect=actual_window), \
                patch("tkinter.simpledialog.askstring",return_value="RESTORE") as ask, \
                patch("tkinter.messagebox.showerror") as error:
            desktop.main()
            assert error.call_count == 1 and not opened and path.is_file()
            held.rename(delta)
            desktop.main()
            assert len(opened) == 1 and ask.call_count == 2 and error.call_count == 1
            assert ask.call_args.args[0] == "可重试恢复到空主库"
        with cli_store(path) as store:
            assert store.timeline.find("ollama","合成存档")
            store.archive.verify()
        print("Manage entry real Tk, DPAPI failure and explicit retry OK")


if __name__ == "__main__":
    run()

