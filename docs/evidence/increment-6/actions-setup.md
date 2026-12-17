# GitHub Actions setup for monthly card publication

**Status: configured and owner-accepted for manual publication (2026-12-01).** The owner completed a manual run through preparation, preview review, approval, R2 publication and state persistence, then opened the newest versioned card URL and confirmed the rendered card. The workflow source is `.github/workflows/monthly-card.yml`. The scheduled trigger is configured but remains gated by `ENABLE_COLLECTOR_SCHEDULE`; a scheduled run was observed on 2026-12-16, but its stale catalog baseline correctly prevented publication.

## Repository variables

Set these under **Settings → Secrets and variables → Actions → Variables**:

| Name | Value |
|---|---|
| `CLOUDFLARE_ACCOUNT_ID` | Account ID for the R2 bucket. |
| `WEBB_SKYFRAME_R2_BUCKET` | `webb-skyframe-bucket`; optional because this is the workflow default. |
| `ENABLE_COLLECTOR_SCHEDULE` | Leave unset or `false` for the first manual run. Set to `true` only after manual publication succeeds. |

## Repository read-only R2 secrets

Create a Cloudflare R2 S3 API token with **Object Read** permission, scoped to the `webb-skyframe-bucket` bucket. Store its values as repository secrets:

| Secret | Value |
|---|---|
| `CLOUDFLARE_R2_READ_ACCESS_KEY_ID` | R2 S3 Access Key ID. |
| `CLOUDFLARE_R2_READ_SECRET_ACCESS_KEY` | R2 S3 Secret Access Key. |

The preparation job uses this token to read the current published manifest and monthly collector state. It cannot write catalog objects.

## Protected publication environment

Create a GitHub environment named **`catalog-publish`**. Add the owner as a required reviewer and leave **Prevent self-review** disabled so the same owner can start a manual run and approve its publication. Add a Cloudflare R2 S3 API token with **Object Read & Write** permission, scoped to `webb-skyframe-bucket`, as environment secrets:

| Secret | Value |
|---|---|
| `CLOUDFLARE_R2_ACCESS_KEY_ID` | R2 S3 Access Key ID. |
| `CLOUDFLARE_R2_SECRET_ACCESS_KEY` | R2 S3 Secret Access Key. |

The publication job waits at this environment after the preparation artifact is available. Inspect the artifact before approving. It contains `photo-1024.png`, `real-card.png`, and `real-card.svg` along with the validated bundle and base catalog manifest. GitHub's approval panel does not render these images inline; download the linked artifact from the workflow summary to view them.

## Rejection-state environment

Create a second environment named **`collector-state`** with no required reviewer. Add the same bucket-scoped Object Read & Write token as environment secrets using the same two secret names above. This environment is used only by the conditional job that records an explicit rejection after the publication environment is denied. If it requires approval, the rejection journal cannot be updated.

## First run and schedule

1. Confirm the repository is public or its GitHub plan supports required reviewers for environments.
2. Leave `ENABLE_COLLECTOR_SCHEDULE` unset/false and choose **Actions > Prepare and publish monthly Webb card > Run workflow**. The manual form lets you choose whether to fall back to the previous UTC exposure month (default: yes), the maximum candidate products to evaluate per month (default: five; choices: 1, 3, 5, 8, 12, 16, 24 or 32), and the maximum Horizons/FITS OBSGEO position difference in kilometers (default: 10; choices: 1, 2, 5, 10, 15, 25, 50 or 100).
3. When preparation completes, open the artifact from the run summary and inspect the source photo and rendered card. Approve the `catalog-publish` deployment to publish; reject it to record the decision and leave the live pointer unchanged.
4. Check the publication receipt and live catalog response. Only then set `ENABLE_COLLECTOR_SCHEDULE=true`.

Scheduled runs use the same defaults: try up to five candidates in the current UTC exposure month, then the previous month if no eligible candidate is prepared, with a 10 km Horizons/FITS OBSGEO threshold. The tolerance is compared at MJD-AVG and is recorded in each successful FITS verification result. Each month is bounded to 25 minutes; the preparation job timeout is 90 minutes. The schedule is Monday, Tuesday and Wednesday at 07:17 in `America/Santiago`. On Wednesday 2026-12-02, no `schedule` run appeared by 08:46 local time even though the workflow was active, the schedule was present on `main`, and manual dispatch had succeeded. The previous 07:00 time fell at the top of the hour, when GitHub documents that scheduled events may be delayed or dropped under load. Moving to 07:17 reduces that risk but does not guarantee delivery; observe the next scheduled window. If GitHub creates a run but skips `prepare`, check that the repository variable `ENABLE_COLLECTOR_SCHEDULE` is exactly lowercase `true`. Increment 7 adds retirement and cleanup to the same approval-gated publication job. See [increment-7 Actions trial](../increment-7/actions-trial.md).

## Stale preview incident and recovery

Run [49720954643](https://github.com/sebastianolmos/webb-skyframe/actions/runs/49720954643) was prepared from `9a5ea489b4c244453a15cbc7cf2ab3ce4213111f`, before the compact renderer update, and was approved after the remote catalog had moved from `published-increment-6-actions-49490598178` to `published-render-20261217-v2-catalog-only`. The publisher detected that its recorded base pointer no longer matched `catalog/published.json` and stopped before uploading catalog objects or changing the pointer. This was the intended stale-generation safeguard, not an R2 credential or bucket failure.

The workflow now stamps each candidate with its source revision and renderer version, records the renderer version in the render receipt, and verifies the preview bytes against that receipt. The protected publish job rejects an artifact whose source is not the current `main` revision or whose renderer is outdated; the existing remote-pointer check remains in place. Do not retry publication from the old artifact. Start a new run from `main`, inspect its newly generated preview, then approve it. A pointer change after preparation still requires a fresh run against the new baseline.

The workflow uses bucket-scoped S3-compatible R2 credentials as described in Cloudflare's [R2 S3 API guide](https://developers.cloudflare.com/r2/get-started/s3/) and the documented [R2 authentication and permissions](https://developers.cloudflare.com/r2/api/tokens/). GitHub documents [environment reviewer approvals](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments) and [workflow artifacts](https://docs.github.com/en/actions/tutorials/store-and-share-data).
