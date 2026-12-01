# Increment 6: gradual monthly sampling

`scripts/sample-mast-month.py` builds a small review queue from a completed MAST product inventory for one exposure month. It reuses the preparation path and `visual-filter-1` from increment 4: calibrated FITS validation, WCS/scene preparation, independent Horizons check, offline rebuild and render checks. Passing those machine checks creates a **pending review** item; only explicit owner approval counts toward the monthly catalog target. It writes local ignored FITS and prepared bundles; it does not publish to Cloudflare R2.

## Run gradually

First ensure a complete inventory exists for the month. For a month with no prepared candidates, such as April 2022, the completed inventory is recorded in `inventory/monthly/2022-04/20261127T194007.151190Z/summary.json`. Then prepare one candidate for your review:

```powershell
.venv\Scripts\python.exe scripts/sample-mast-month.py --month 2022-04 --total-per-month 10 --target 1
```

The sampler automatically creates or refreshes the gallery when it finishes; its final JSON output includes `reviewGallery`. To open or rebuild it later, run:

```powershell
.venv\Scripts\python.exe scripts/review-mast-month.py --month 2022-04 --gallery
```

The gallery is `downloads/increment-6/sampling-state/<YYYY-MM>/review-gallery.html`. It embeds each card preview and shows the product ID plus example approve/reject commands. After every recorded decision, the script regenerates this same file; an open gallery reloads every five seconds, so the reviewed sample disappears automatically. To approve all samples still pending after you reject the ones you do not want, run:

```powershell
.venv\Scripts\python.exe scripts/review-mast-month.py --month 2022-04 --approve-all
```

This records owner approval for every currently pending bundle that passes local bundle validation, then refreshes the gallery. It does not purge files. You can also list pending products as JSON:

```powershell
.venv\Scripts\python.exe scripts/review-mast-month.py --month 2022-04 --list
```

Approve or reject a product by its ID. Rejection requires a reason; `--purge-local` also deletes that sample's prepared bundle and retained FITS after recording the decision.

```powershell
.venv\Scripts\python.exe scripts/review-mast-month.py --month 2022-02 --product-id jw01057004001_02102_00001_nrcb1_cal --decision approve
.venv\Scripts\python.exe scripts/review-mast-month.py --month 2022-02 --product-id jw01057004001_02103_00001_nrcb3_cal --decision reject --reason "dust or telescope artifact" --purge-local
```

The sampler counts increment-4 accepted bundles and owner-approved increment-6 samples toward the target. Pending reviews reserve spaces, so it will not prepare more until you resolve enough existing samples. Rejected products remain in the outcome journal and are not sampled again. Earlier increment-6 outcomes marked `accepted` are treated as pending review until you approve or reject them. The random seed and candidate outcomes persist locally; the same randomized order resumes. Failed candidates are skipped unless explicitly retried with `--retry-failed`.

`--total-per-month` defaults to 10 and establishes the configured monthly ceiling; `--target` is the desired owner-approved count and must be from 1 through that ceiling. Pending reviews reserve target places. If you reject samples and approvals plus pending reviews fall below the target, rerun the same sampler command to prepare replacements. The default work cap is five candidate evaluations per invocation and 30 minutes; change those limits with `--max-candidates-this-run` and `--max-minutes-this-run`. The current candidate is allowed to finish when the time limit passes.

If there is no completed product inventory for the month, create one first:

```powershell
.venv\Scripts\python.exe scripts/count-mast-month.py --month 2022-03 --page-size 250 --product-batch-size 100 --timeout-seconds 90
```

To inventory an inclusive month range in chronological order, use the PowerShell wrapper. It stops at the first failed month. If it stops, rerun it beginning at the failed month so earlier months are not counted again:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\count-mast-month-range.ps1 -StartMonth 2023-03 -EndMonth 2026-11
```

To run the sampler for every month in an inclusive range with the same monthly target and work cap, use:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\sample-mast-month-range.ps1 -StartMonth 2023-02 -EndMonth 2026-11 -TotalPerMonth 13 -TargetPerMonth 13 -MaxCandidatesThisRun 50
```

The sampling wrapper does not create missing inventories: run the inventory wrapper first for any months that have not been counted. Each monthly sample run remains independently bounded by `MaxCandidatesThisRun` and `MaxMinutesThisRun` (30 minutes by default); the wrapper processes months sequentially and stops if a month fails. Optional wrapper parameters include `-MaxMinutesThisRun`, `-TimeoutSeconds` and `-RetryFailed`.

## Outputs and state

- Persistent state and candidate outcomes: `downloads/increment-6/sampling-state/<YYYY-MM>/` (ignored local files).
- Downloaded calibrated FITS files: `downloads/increment-6/fits/<YYYY-MM>/` (ignored local files).
- Prepared pending-review and owner-approved bundles: `downloads/increment-6/prepared/<YYYY-MM>/` (ignored local files).
- Per-run JSON reports: `docs/evidence/increment-6/sampling/<YYYY-MM>/run-<UTC timestamp>.json`.

The report records the inventory digest, randomization seed, requested target, owner-approved and pending-review counts, candidate outcomes, work limits and whether the approved target was met. Candidate selection is randomized from the full completed inventory using a persisted seed; it is not the first N rows from MAST. It randomizes candidate order, not the final published catalog order.

## First machine-eligible samples

On 2026-11-28 UTC, the old sampler completed its end-to-end path for one machine-accepted image in February and one in March 2022. Both passed the image checks, `visual-filter-1`, bundle construction, independent FITS/Horizons verification, two offline bundle rebuilds and two network-disabled renders. Their orbit files use `resolved-orbit-2` and contain no historical time-window tracks. The review-aware sampler treats these earlier `accepted` outcomes as pending owner review; the old reports below document the machine decision only.

- February: [`run-20261128T003708.839802Z.json`](2022-02/run-20261128T003708.839802Z.json), product `jw01134001003_02105_00001_nrcalong_cal`.
- March: [`run-20261128T003806.490088Z.json`](2022-03/run-20261128T003806.490088Z.json), product `jw01160022001_02103_00004_nrcb2_cal`.

During this work, an attempted same-month retry first ran without MAST network access; those connection failures are retained as retryable journal entries. The successful runs used `--retry-failed`. A separate diagnostic on the February FITS found that `EPH_TIME` (the epoch associated with FITS `OBSGEO-X/Y/Z`) differs from image-midpoint `MJD-AVG` by 28.236 seconds. The independent verifier now compares FITS `OBSGEO` to Horizons at `EPH_TIME`; the rendered orbit state still uses `MJD-AVG`, the image midpoint. This avoids confusing the two valid but distinct header epochs.

These two prepared examples demonstrate the processing flow, not the archive-wide acceptance yield or optimal catalog size. They are not owner-approved for publication until an explicit review decision is recorded. Cloudflare publication, catalog pointer changes, and a policy for re-evaluating previously accepted products after filter revisions remain later increment work.

The old version-1 cache migration was also exercised offline against a temporary copy of the retained increment-4 real bundle: the build passed, emitted `resolved-orbit-2` and `horizons-vector-inputs-2`, retained Earth at two required epochs and Moon/Webb at one each, and emitted no track fields. The retained source bundle was not modified.
