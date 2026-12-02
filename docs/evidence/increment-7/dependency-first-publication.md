# Increment 7 publication ordering

Verified locally on 2026-12-01 with an isolated filesystem store under ignored `downloads/increment-6/`. No R2 objects were read or written.

The preparation receipt now names a separate cleanup receipt. That durable receipt records the base generation and pointer digest, baseline entry count, target generation, manifest key and digest, exact target pointer digest, active limit, and each newly retired card's four resource keys. The publisher validates it against the preparation receipt and target manifest. It checks the live pointer digest against the package baseline before writing, verifies the new objects and manifest after upload, stores and verifies the cleanup receipt at `collector/retirement/<generation>.json`, then changes and rereads `catalog/published.json`. With the temporary 808-card limit, a retirement is allowed only from a baseline of 808 entries and must retire exactly one card.

The test invokes `scripts/publish-increment-6-catalog.ps1` through its normal entry point with `-LocalStoreDirectory`. It starts with two synthetic active cards, adds C under a limit of two, and injects an interruption after writing the cleanup receipt. The pointer still names the old manifest while the receipt is present. A retry finishes the switch. A further retry recognizes the already published pointer. The resulting pointer bytes match the prepared package. A second local publication under the 808-card limit confirms that an empty retirement list also publishes successfully. The local stores are removed after the test.

Run from the repository root:

```powershell
python -m unittest discover -s scripts -p test_catalog_retention.py -v
python -m py_compile scripts/catalog_retention.py scripts/prepare-increment-6-catalog.py
git -c safe.directory=C:/Users/sebam/projects/webb-skyframe diff --check
```

Observed: four tests passed, including interruption and two successful publisher invocations. Python compilation and whitespace checks passed. The local script syntax was parsed successfully by Windows PowerShell. The test uses synthetic byte payloads, so it verifies publication ordering and hashes; route rendering and deletion are covered by later steps.
