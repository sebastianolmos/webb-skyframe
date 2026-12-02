# Increment 7 local cleanup and recovery

Verified locally on 2026-12-01. No production R2 objects were read or changed.

The publisher calls `scripts/cleanup-increment-7-catalog.py` after confirming the new pointer while holding the catalog writer lock. The cleanup command persists `collector/retirement/<generation>.status.json` as `pending`, waits the full grace interval, rereads the current pointer and its digest-checked manifest, and compares all four resource keys of retired cards against every active key. It checks the pointer before each exclusive deletion. A successful run marks the status `complete`. A standalone retry takes the same lock, follows durable publication receipts back from a newer generation when necessary, waits again and recomputes references. Missing objects are already resolved.

Run from the repository root:

```powershell
python -m unittest discover -s scripts -p test_catalog_retention.py -v
python -m py_compile scripts/cleanup-increment-7-catalog.py scripts/catalog_retention.py scripts/prepare-increment-6-catalog.py
cd worker
npm.cmd test -- --run
```

Observed: four Python tests passed. The integrated synthetic scenario started with A and B active, shared B's sky key with A, then approved C with a local limit of two. After pointer confirmation, an injected interruption left cleanup `pending`. Another run deleted one exclusive key and failed. The next run waited two seconds, deleted the remaining two exclusive keys, kept the shared sky key and marked cleanup `complete`. A repeat waited again and reported zero deletions. The stored `state/github-current.svg` bytes stayed identical throughout. A standalone retry after a synthetic newer generation followed its receipt chain and completed without further deletes. The Worker suite passed 17 tests, including a retired direct URL returning `410` while `/github/current.svg` continued returning the saved SVG after its source resources were removed. Vitest emitted the existing restricted-parent-directory static-analysis warning. Python compilation and `git diff --check` passed.

The remote recovery command is `python scripts/cleanup-increment-7-catalog.py --generation <published-generation>` from an environment with the pinned R2 SDK and the same scoped R2 credentials as the publication job. This command has been exercised against the isolated local store; it has not been run against production. The approved Actions trial remains to verify actual R2 deletion, origin responses and the 60-second interval. If a generation must be rolled back after cleanup, restore its deleted inputs before changing the pointer.
