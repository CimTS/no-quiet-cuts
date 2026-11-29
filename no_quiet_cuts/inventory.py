"""Canonical test identities and the version 1 baseline format."""

import hashlib
import re
from dataclasses import dataclass

from . import __version__


class Refusal(Exception):
    def __init__(self, rule, reason):
        super().__init__(reason)
        self.rule = rule


class InvalidEvidence(Refusal):
    def __init__(self, reason):
        super().__init__("invalid_evidence", reason)


def normalized_ids(values):
    ids = []
    for value in values:
        if not isinstance(value, str) or not value.strip() or any(c in value for c in "\r\n\0"):
            raise InvalidEvidence("a test ID is empty or contains a line break or NUL")
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise InvalidEvidence("a test ID is not valid UTF-8") from exc
        ids.append(value.replace("\\", "/"))
    if len(ids) != len(set(ids)):
        raise InvalidEvidence("multiple cases have the same normalized ID")
    return tuple(sorted(ids))


def fingerprint(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def digest(values):
    h = hashlib.sha256()
    for value in normalized_ids(values):
        h.update(value.encode("utf-8") + b"\n")
    return h.hexdigest()


@dataclass(frozen=True)
class Group:
    count: int
    digest: str
    hashes: frozenset[str]
    ids: tuple[str, ...] | None

    @classmethod
    def measure(cls, values):
        ids = normalized_ids(values)
        return cls(len(ids), digest(ids), frozenset(map(fingerprint, ids)), ids)

    def summary(self):
        return {"count": self.count, "digest": self.digest}

    def record(self, with_ids):
        result = {**self.summary(), "id_hashes": sorted(self.hashes)}
        if with_ids:
            result["ids"] = list(self.ids)
        return result


def valid_hash(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def read_group(obj):
    if not isinstance(obj, dict):
        raise ValueError
    count, checksum, hashes = obj["count"], obj["digest"], obj["id_hashes"]
    if type(count) is not int or not valid_hash(checksum) or not isinstance(hashes, list):
        raise ValueError
    if not all(map(valid_hash, hashes)) or len(hashes) != count or hashes != sorted(set(hashes)):
        raise ValueError
    if not count and checksum != digest([]):
        raise ValueError
    group = Group(count, checksum, frozenset(hashes), None)
    if "ids" not in obj:
        return group
    if not isinstance(obj["ids"], list):
        raise ValueError
    named = Group.measure(obj["ids"])
    if list(named.ids) != obj["ids"] or named.digest != checksum or named.hashes != group.hashes:
        raise ValueError
    return named


@dataclass(frozen=True)
class Inventory:
    collected: Group
    skipped: Group

    @classmethod
    def measure(cls, collected, skipped):
        group = Group.measure(collected)
        if not group.count:
            raise Refusal("empty_suite", "the runner collected no tests")
        return cls(group, Group.measure(skipped))

    def baseline(self, runner, command, with_ids):
        return {
            "version": 1,
            "tool_version": __version__,
            "runner": runner,
            "command": command,
            "collected": self.collected.record(with_ids),
            "skipped": self.skipped.record(with_ids),
        }

    @classmethod
    def load(cls, obj):
        try:
            if type(obj["version"]) is not int or obj["version"] != 1:
                raise ValueError
            if obj["runner"] not in ("pytest", "junit"):
                raise ValueError
            if not all(
                isinstance(obj[k], str) and obj[k].strip() for k in ("tool_version", "command")
            ):
                raise ValueError
            inventory = cls(read_group(obj["collected"]), read_group(obj["skipped"]))
            if not inventory.collected.count:
                raise ValueError
            return inventory
        except (TypeError, KeyError, ValueError, InvalidEvidence) as exc:
            raise Refusal("invalid_baseline", "invalid or unsupported baseline contents") from exc
