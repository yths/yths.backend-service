import pkgutil
import re

import capture_preview
import jobs


# A stream added without a staged entry leaves the README picturing a service that lacks it.
def test_every_stream_has_a_staged_entry() -> None:
    streams = sorted(module.name for module in pkgutil.iter_modules(jobs.__path__))
    assert sorted(capture_preview.STAGED) == streams


# Staging an entry changes nothing a reader sees until the picture is drawn and committed.
def test_the_committed_picture_shows_every_staged_stream() -> None:
    picture = capture_preview.OUTPUT.read_text(encoding="utf-8")
    # A cell is its text padded to the column with non-breaking spaces.
    missing = [stream for stream in capture_preview.STAGED if not re.search(f">{stream}(&#160;)*<", picture)]
    assert not missing, f"run capture_preview.py: the picture lacks {missing}"


# The picture is tracked: a clock or a Redis server in it would change the file on every run.
def test_drawing_twice_gives_the_same_picture() -> None:
    assert capture_preview.draw() == capture_preview.draw()
