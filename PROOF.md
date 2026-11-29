# Proof of the refusal rules

The first run at the tests-only stage failed all 75 cases. The completed 90-case suite also failed all 90 when replayed against the package-free tree at `14cdef2`. The implementation passed all 90 on Python 3.11 and 3.14, with zero failures or skips.

Each row below is a focused pytest test of the public command. The self-proof creates a temporary Git repository, disables one guard, restores it, then applies the same removal again. The numbers are **pytest exit codes**. Red and revert each require one failed assertion because the defective CLI accepted the candidate (exit 0). Green requires one passing test because the intact CLI refused it (exit 1). A crash or a different refusal cannot satisfy the proof.

| Case in `tests/test_rules.py` | Red | Green | Revert |
|---|---:|---:|---:|
| `test_missing` | 1 | 0 | 1 |
| `test_missing_even_when_suite_grows` | 1 | 0 | 1 |
| `test_renamed` | 1 | 0 | 1 |
| `test_swapped` | 1 | 0 | 1 |
| `test_equal_count_different_digest` | 1 | 0 | 1 |
| `test_newly_skipped` | 1 | 0 | 1 |
| `test_skipped_digest` | 1 | 0 | 1 |
| `test_collection_error_despite_zero_exit` | 1 | 0 | 1 |
| `test_new_tests_need_permission` | 1 | 0 | 1 |

Renames, swaps and equal-count digest drift remove the same identity comparison. Each example independently kills that mutant. The collection-error example retains a healthy test and forces pytest to exit zero, isolating the observer's error signal from the empty-suite and process-exit checks.

To replay the table, run the following from this checkout. The tenth test snapshots the guard's own digest tests in another temporary repository, renames one at unchanged count, and checks the exact missing and added IDs.

```sh
python -m pytest -q -s tests/test_self_proof.py
```
