import hashlib

import pytest


def test_digest_is_sorted_utf8_with_final_lf():
    from no_quiet_cuts.inventory import digest

    assert digest(["λ", "a"]) == hashlib.sha256("a\nλ\n".encode()).hexdigest()
    assert digest([]) == hashlib.sha256(b"").hexdigest()


def test_separators_are_normalized_before_duplicate_detection():
    from no_quiet_cuts.inventory import InvalidEvidence, normalized_ids

    assert normalized_ids([r"t\mod::case"]) == ("t/mod::case",)
    with pytest.raises(InvalidEvidence):
        normalized_ids([r"t\mod::case", "t/mod::case"])
