"""Atomic JSON files and independent trust pins for baselines in the worktree."""

import hashlib
import json
import os
import tempfile
from pathlib import Path

from .inventory import Refusal


def json_bytes(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=True) + "\n").encode("utf-8")


def atomic_write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def same_file(left, right):
    if left.resolve() == right.resolve():
        return True
    return left.exists() and right.exists() and left.samefile(right)


def checkout_root(repo):
    for directory in (repo, *repo.parents):
        metadata = directory / ".git"
        if metadata.is_file() or (metadata / "HEAD").is_file():
            return directory
    return repo


def trust_pin(repo, path):
    root = checkout_root(repo.resolve())
    slot = Path(os.path.abspath(path))
    if not (slot.is_relative_to(root) or path.resolve().is_relative_to(root)):
        return None
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    if not state.is_absolute() or state.resolve().is_relative_to(root):
        raise Refusal("baseline_trust", "an in-tree baseline needs a trusted external state directory")
    name = hashlib.sha256(os.fsencode(slot)).hexdigest()
    pin = state / "no-quiet-cuts" / "pins" / name
    if pin.resolve().is_relative_to(root):
        raise Refusal("baseline_trust", "the trust pin must be outside the candidate checkout")
    return pin


def checksum(data):
    return hashlib.sha256(data).hexdigest().encode("ascii") + b"\n"


def save_baseline(path, pin, data):
    if pin:
        pin.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    atomic_write(path, data)
    if pin:
        atomic_write(pin, checksum(data))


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
