# no-quiet-cuts
A test-suite guard that refuses a change when tests quietly disappear, get renamed or swapped, or start skipping, even if the count still looks right.

A green suite proves nothing if it got smaller to get there. no-quiet-cuts pins a digest of every collected test ID and every skipped test ID. It refuses any change where a test vanished, was renamed or swapped, or newly skips, even when the total count stays the same. Updating the baseline is a deliberate, separate step, never a side effect. Pair it with no-free-pass: the fix is proven, and the suite didn't shrink to get there.