# Admission order and active-card ceiling

Local check on 2026-12-01. No remote objects were read or changed.

The temporary live ceiling is 808 cards in `scripts/catalog_retention.py`, for a single-card Actions retirement exercise after local validation. The owner-selected final ceiling is 1000, recorded separately in the same module. The local synthetic demonstration uses an isolated store and a limit of two. The current live entry count must be checked before enabling retirement; the exercise expects exactly 808 active cards.

The owner reported that `catalog/published.json` pointed to `catalog/37085f73d4f00666d896c11e1367c2317589e05a4956cf4926b819c5dd2694a7.json`. The downloaded copy of that manifest had generation `published-increment-6-actions-46736389921`, 808 active `entries` and one `retired` record. Its locally computed SHA-256 was `37085f73d4f00666d896c11e1367c2317589e05a4956cf4926b819c5dd2694a7`, matching the key. This establishes the baseline at the time of the owner's pointer check. The Actions publication must reread the pointer and count at execution time.

The initial 807-entry package at `downloads/increment-6/catalog-published-increment-6-20261130t230212z/` has two admission cohorts in manifest order. Six entries have catalog version `published-demo-1` and 801 have `published-increment-6-20261130t230212z`. The Python check loaded this package, reconstructed those counts and assigned a synthetic new entry to a third cohort. Sorting used cohort position and ID. It did not use `entryTime`.

Run from the repository root:

```powershell
python -m py_compile scripts/catalog_retention.py scripts/prepare-increment-6-catalog.py
npm.cmd run build
cd worker
npm.cmd test -- --run
```

Observed: Python compilation passed, the root TypeScript/Vite build passed, and all 16 Worker tests passed across three files. Vitest emitted the existing Cloudflare static-analysis warning for restricted parent-directory access. `git diff --check` passed. The package builder was not run against its existing output directory, so the preserved local generation remains untouched.

The next prepared manifest will contain `admissionGenerations` and `admissionGeneration`. The Worker accepts legacy manifests without these fields. The admission metadata is outside the card-version digest. Retirement selection and deletion belong to the later steps of increment 7.
