"""Atomic JSON files and independent trust pins for baselines in the worktree."""

import hashlib
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .inventory import Refusal


def json_bytes(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=True) + "\n").encode("utf-8")


def atomic_write(path, data):
    descriptor, name = tempfile.mkstemp(dir=path.parent)
    temp = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def resolved(path):
    try:
        return path.resolve()
    except RuntimeError as exc:  # Python 3.11/3.12 signal a symlink loop this way.
        raise Refusal("invalid_path", "a path contains a symbolic link loop") from exc


def same_file(left, right):
    if resolved(left) == resolved(right):
        return True
    return left.exists() and right.exists() and left.samefile(right)


def checkout_root(repo):
    for directory in (repo, *repo.parents):
        metadata = directory / ".git"
        if metadata.is_file() or (metadata / "HEAD").is_file():
            return directory
    return repo


def visits_tree(path, root):
    # A trusted-looking link can pass through a checkout and point back outside.
    pending = [path.absolute()]
    followed = set()
    while pending:
        candidate = pending.pop()
        if Path(os.path.abspath(candidate)).is_relative_to(root) or resolved(
            candidate
        ).is_relative_to(root):
            return True
        for part in (candidate, *candidate.parents):
            if part.is_symlink():
                link = resolved(part.parent) / part.name
                if link not in followed:
                    followed.add(link)
                    pending.append(part.parent / part.readlink())
    return False


def trust_pin(repo, path):
    root = checkout_root(repo.resolve())
    slot = Path(os.path.abspath(path))
    if not visits_tree(path, root):
        return None
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    if not state.is_absolute() or visits_tree(state, root):
        raise Refusal(
            "baseline_trust", "an in-tree baseline needs a trusted external state directory"
        )
    name = hashlib.sha256(os.fsencode(slot)).hexdigest()
    pin = state / "no-quiet-cuts" / "pins" / name
    if visits_tree(pin, root) or visits_tree(pin.with_suffix(".lock"), root):
        raise Refusal("baseline_trust", "the trust pin must be outside the candidate checkout")
    return pin


def checksum(data):
    return hashlib.sha256(data).hexdigest().encode("ascii") + b"\n"


@contextmanager
def snapshot_lock(pin):
    with pin.with_suffix(".lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        yield  # Closing the descriptor releases the lock, including after an exception.


def save_baseline(path, pin, data):
    if pin is None:
        atomic_write(path, data)
        return
    pin.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with snapshot_lock(pin):
        previous = pin.read_bytes() if pin.exists() else None
        atomic_write(pin, checksum(data))
        try:
            atomic_write(path, data)
        except OSError:
            if previous is None:
                pin.unlink()
            else:
                atomic_write(pin, previous)
            raise


def read_baseline(path, pin):
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise Refusal("invalid_baseline", "cannot read the baseline") from exc
    if pin:
        try:
            trusted = pin.read_bytes()
        except OSError:
            trusted = None
        if checksum(data) != trusted:
            raise Refusal("baseline_trust", "the in-tree baseline has no matching trusted snapshot")
    return data
