# Increment 7 retirement selection

Locally verified on 2026-12-01. This change prepares catalog membership only. It did not write to R2.

The preparer assigns admission generations, enforces the configured active-card limit, preserves retired pairs, skips previously retired product IDs in the approval journal, and records newly retired IDs and versions in its preparation receipt. Only resources for new cards that remain active are staged. The Worker already selects from `entries` and returns 410 for a pair listed in `retired`.

Run from the repository root:

```powershell
python -m unittest discover -s scripts -p test_catalog_retention.py -v
python -m py_compile scripts/catalog_retention.py scripts/prepare-increment-6-catalog.py
git -c safe.directory=C:/Users/sebam/projects/webb-skyframe diff --check
```

Observed: four tests passed. With A and B active, A admitted first and C approved last but exposed earlier, a limit of two retained B and C and retired A. The fourth test invoked the preparer's normal `main()` entry point with a synthetic two-card base manifest and one synthetic approved card. It wrote a complete local pointer, digest-checked manifest and preparation receipt in a temporary directory under ignored `downloads/increment-6/`. The manifest contained B and C as active entries and A once in `retired`. The receipt recorded four staged objects for C. Running the same generation a second time against the same output succeeded. The temporary directory was removed by the test. A nonpositive limit and an active/retired identity collision failed validation. Compilation and diff whitespace checks passed.

The origin responses, grace interval and deletion retry are scheduled for the later increment-7 steps.
