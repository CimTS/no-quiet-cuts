# no-quiet-cuts

A green suite can lose a test and still report the same count. no-quiet-cuts records the IDs that a trusted suite collects and the IDs that skip. A later check refuses a missing test, a same-count replacement, or a change in the skip set. Updating the reference takes a separate `snapshot`.

## Install

Use Python 3.11 or later. The tool has no runtime package dependencies. Install pytest and the project's own test dependencies in the environment that runs the suite.

```sh
python -m pip install .
no-quiet-cuts --help
```

From a source checkout, `./no-quiet-cuts` and `python -m no_quiet_cuts` expose the same commands.

## Snapshot and check

Run these commands from a directory outside both checkouts. Take the snapshot from the trusted revision.

```sh
no-quiet-cuts snapshot --repo ../trusted --out baseline.json --with-ids
no-quiet-cuts check --repo ../candidate --baseline baseline.json --receipt decision.json
```

To measure a specific selection, pass a command such as `--test 'python -m pytest tests/unit -m fast'`. A check reuses the baseline command unless you supply `--test`. Commands run in `--repo`. Baseline and receipt paths are relative to the invoking directory.

| Change since the snapshot | Decision |
|---|---|
| Same collected IDs and skip IDs, in any order | Accept |
| Additional tests and every baseline ID still present | Refuse by default. Accept with `--allow-new` if the skip set also matches. List the additions in either case. |
| A baseline ID disappears, even while the total grows | Refuse |
| Same count, different collected digest | Refuse, including with `--allow-new` |
| A test starts skipping, stops skipping, or trades skip status with another test | Refuse |
| Collection fails, the selection is empty, the run fails, or evidence is incomplete | Refuse |

Exit **0** means accepted, **1** means refused, and **2** means a usage or output error. Each decision is one JSON object on stdout. Runner output stays out of it. `--help` displays command usage. Both commands accept `--receipt FILE`, which atomically replaces the file with the decision. A receipt requires its own path. The baseline and receipt are separate writes, so a snapshot can succeed in writing its baseline before a receipt error.

A check reports the runner and command, both measured counts and digests, and a `changes` object when it has two inventories to compare. For example, a rename from `test_bounds` to `test_limit` in `test_math.py` yields `rule: identity_changed`, with the original node ID in `changes.missing` and the replacement in `changes.added` when the baseline includes names.

## Runner evidence

**Pytest.** The default command is `python -m pytest`. A bare `python` in a test command selects the interpreter running the guard. Direct `pytest`, `py.test` and `python -m pytest` commands use a small reporting plugin. The guard first invokes the selection with `--collect-only -q`, then executes it with `-q`. Both passes run serially. The guard disables xdist and strips its worker settings from the command, ini configuration and `PYTEST_ADDOPTS`. The second pass has to collect the same IDs and reach a terminal outcome and teardown for every case.

The plugin records pytest node IDs after deselection. It observes skips in setup, the test body and teardown, including expected failures reported as skipped. A skipped collector, such as a module using `pytest.importorskip`, contributes its own node ID to the skip set. Such an ID can appear there without a corresponding collected test. Collection errors refuse the run even when another hook returns a successful process status.

**Other runners.** Supply a trusted command that runs serially and emits JUnit XML. Use `{report}` anywhere in an argument or write to the file named by `NO_QUIET_CUTS_REPORT`. Each invocation gets a fresh path. Commands are split into arguments with shell-style quoting. A shell requires an explicit invocation.

```sh
no-quiet-cuts snapshot --repo ../trusted --out baseline.json \
  --test 'run-tests --junit={report}'
```

A JUnit case ID is `classname::name`, or just `name` when the class is absent. A `<skipped/>` element marks a skipped case. Nested suites and XML namespaces are supported. The runner must exit zero and report all selected cases, including skips. Errors, failures, duplicate IDs, malformed or missing reports and inconsistent declared counts refuse the operation.

## Baseline and digest

A version 1 baseline records `tool_version`, `runner`, `command`, and two groups named `collected` and `skipped`. Each group has a `count`, a `digest`, and sorted `id_hashes`. With `--with-ids`, it also has a sorted `ids` array.

1. Replace every backslash in each ID with a forward slash. Preserve case, Unicode code points and parameter text. Empty or all-whitespace IDs, NUL, CR, LF and duplicate normalized IDs invalidate the evidence.
2. Sort normalized IDs in ascending Unicode code-point order.
3. Encode each ID as UTF-8 and append one LF byte (`0a`), including after the last ID. Concatenate those bytes with no BOM or other separator.
4. Compute SHA-256 and write its lowercase hexadecimal representation. An empty group hashes zero bytes.

For a collected set with just these two IDs, this command reproduces its digest.

```sh
printf '%s\n' 'test_math.py::test_even' 'test_math.py::test_odd' | sha256sum
```

Each membership hash is SHA-256 of one normalized UTF-8 ID without the LF. These hashes let a check prove every baseline ID survived while listing new tests, even when the baseline omits readable names. With a hash-only baseline, vanished IDs appear in `missing_hashes` and vanished skip IDs in `no_longer_skipped_hashes`. The current run supplies readable names for added and newly skipped IDs.

## Threat model

The candidate is untrusted. The decision depends on a trusted installation of the guard, its runner and adapters, and the baseline selected by the reviewer or CI job. Supply the project root to `--repo`. In CI, read the baseline from a protected artifact or extract it from a trusted base commit into a separate directory. This example reads the blob from `TRUSTED_BASE`, a commit supplied by CI, into `RUNNER_TEMP` outside the checkout.

```sh
git -C candidate show "${TRUSTED_BASE}:ci/baseline.json" > "$RUNNER_TEMP/baseline.json"
no-quiet-cuts check --repo candidate --baseline "$RUNNER_TEMP/baseline.json"
```

For a local baseline inside the checkout, an explicit `snapshot` also pins the file's SHA-256 outside the worktree, under `$XDG_STATE_HOME/no-quiet-cuts/pins` (default `~/.local/state/no-quiet-cuts/pins`). The pin is specific to the local file path. A fresh clone needs an independent baseline or a snapshot of the trusted revision. A check verifies the in-tree pin before using the stored command and rereads the baseline after the run. Local snapshots serialize updates to the same pin. If power loss interrupts an in-tree update, a mismatch refuses checks until a trusted snapshot restores the pair.

### Changes the guard catches

- Deleting a test or deselecting it in `conftest.py` removes its ID from the measured selection.
- Renaming a test, or swapping a strong test for a weaker one with a different ID, changes the digest even if the total stays constant.
- Adding a skip marker or a runtime skip changes the skipped set. Moving a skip between tests changes the digest at the same skip count.
- An import or collection error remains visible to the plugin. An apparently successful run with zero cases also refuses.
- Editing a baseline in the candidate change cannot authorize the new suite when CI uses the trusted external baseline. An edited in-tree copy fails its independent pin.

### Limits

A replacement that keeps the exact same ID and outcome, including an assertion weakened to `assert True`, produces the same inventory. A regression-proof gate can separately test whether a focused assertion goes red on the original bug, green on the fix, and red when the fix is reverted. [no-free-pass](https://github.com/CimTS/no-free-pass)

The guard executes project code with the runner's permissions. A malicious plugin can falsify in-process observations, and a custom JUnit adapter can fabricate cases. A process that can rewrite the guard, its trust state or its external reference can compromise future decisions. Run untrusted changes in an isolated job with independently protected inputs. Keep the baseline snapshot step under reviewer control. A stable command, environment and parameter IDs make the measurements reproducible.

## Development

Install pytest and Ruff to run the checks. The self-proof uses Git and temporary repositories. It removes individual refusal rules and checks the resulting command verdicts.

```sh
python -m pytest -q
ruff check .
python -m pytest -q -s tests/test_self_proof.py
```

The recorded red, green and revert results are in [PROOF.md](PROOF.md).

## License

Copyright 2026 CimTS. Licensed under the Apache License, Version 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
