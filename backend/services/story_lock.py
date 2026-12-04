"""Single-host mutation lock shared by API requests and production workers."""
import fcntl
import hashlib
import os
from contextlib import contextmanager
from pathlib import Path


class StoryBusy(RuntimeError):
    pass


@contextmanager
def mutation_lock(story_id):
    root = Path(os.environ.get('STORAGE_DIR') or Path(__file__).resolve().parents[2] / 'storage') / '.story_locks'
    root.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha256(str(story_id).encode()).hexdigest()
    with (root / name).open('a') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise StoryBusy('This video is being updated; wait for its current job') from exc
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)
