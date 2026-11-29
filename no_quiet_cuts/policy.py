"""Compare inventories. Counts choose the question, IDs answer it."""

from .inventory import digest, fingerprint


def changes(before, after):
    added = [name for name in after.ids if fingerprint(name) not in before.hashes]
    removed_hashes = before.hashes - after.hashes
    removed = [name for name in before.ids or () if fingerprint(name) in removed_hashes]
    return added, removed, sorted(removed_hashes) if before.ids is None else []


def collection_rule(before, after, allow_new):
    if before.count == after.count:
        if before.digest != after.digest:
            return "identity_changed"
        if before.hashes != after.hashes:
            return "invalid_baseline"
    elif before.hashes - after.hashes:
        return "missing"
    else:
        retained = [name for name in after.ids if fingerprint(name) in before.hashes]
        if digest(retained) != before.digest:
            return "invalid_baseline"
        if not allow_new:
            return "new_tests"
    return None


def skip_rule(before, after):
    if after.count > before.count:
        return "newly_skipped"
    if before.digest != after.digest:
        return "skipped_changed"
    if before.hashes != after.hashes:
        return "invalid_baseline"
    return None


def compare(before, after, allow_new):
    added, missing, unknown = changes(before.collected, after.collected)
    new_skips, unskipped, unknown_skips = changes(before.skipped, after.skipped)
    rule = collection_rule(before.collected, after.collected, allow_new)
    return rule or skip_rule(before.skipped, after.skipped), {
        "added": added,
        "missing": missing,
        "missing_hashes": unknown,
        "newly_skipped": new_skips,
        "no_longer_skipped": unskipped,
        "no_longer_skipped_hashes": unknown_skips,
    }


REASONS = {
    "identity_changed": "the collected count is unchanged but the IDs differ",
    "invalid_baseline": "the baseline digest and its membership hashes disagree",
    "missing": "one or more baselined tests are missing",
    "new_tests": "additional tests require --allow-new",
    "newly_skipped": "additional tests skipped",
    "skipped_changed": "the set of skipped IDs changed",
}
