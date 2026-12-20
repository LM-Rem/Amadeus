"""Exercise a pre-favorites snapshot and new deltas in isolated installed builds."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def run():
    builds = Path("build/windows-preview").resolve()
    manager = builds / "Amadeus-Manager-0.1.0-preview.6.pyz"
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "preview"
        db = Path(tmp) / "fixture.sqlite"

        def manage(*args):
            subprocess.run([sys.executable, manager, "--root", root, *args], check=True)

        def exercise(version, program):
            directory = root / "versions" / version
            header = """
import sys
from pathlib import Path
from amadeus.core import Chat, cli_store
from amadeus.providers import Mock
from amadeus.management import page
import amadeus.core
assert Path(amadeus.core.__file__).resolve().is_relative_to(Path.cwd())
path = Path(sys.argv[1])
"""
            subprocess.run([sys.executable, "-B", "-E", "-c", header + program, db],
                           cwd=directory, check=True)

        old, new = "0.1.0-preview.5", "0.1.0-preview.6"
        for version in (old, new):
            manage("install", builds / f"Amadeus-{version}.zip")
        manage("activate", new)
        manage("launch", "smoke")
        exercise(old, """
with cli_store(path) as store:
    assert not store.db.execute("SELECT 1 FROM sqlite_master WHERE name='favorites'").fetchone()
    chat = Chat(store, Mock(0), 'dual')
    assert chat.send('合成星图', lambda _: None) == 'done'
    store.archive.export()
    assert chat.send('合成星云', lambda _: None) == 'done'
""")
        exercise(new, """
with cli_store(path) as store:
    store.archive.verify()
    keep, remove = page(store,'mock','demo').rows
    for row in (keep, remove):
        store.timeline.set_favorite('mock',row.turn_id,True)
    store.timeline.erase('mock',store.timeline.preview('mock',remove.seq))
    store.archive.verify()
path.rename(path.with_suffix('.retained'))
with cli_store(path,recover=True) as store:
    store.timeline.build()
    saved, = page(store,'mock','demo','favorites').rows
    assert saved.turn_id == keep.turn_id and saved.value.question == '合成星云'
    assert not store.timeline.find('mock','星图')
    store.archive.verify()
""")
        print("pre-favorites snapshot, mixed deltas, deletion and rebuild OK")


if __name__ == "__main__":
    run()
