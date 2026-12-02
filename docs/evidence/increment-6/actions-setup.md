# GitHub Actions setup for monthly card publication

**Status: configured and owner-accepted for manual publication (2026-12-01).** The owner completed a manual run through preparation, preview review, approval, R2 publication and state persistence, then opened the newest versioned card URL and confirmed the rendered card. The workflow source is `.github/workflows/monthly-card.yml`. The scheduled trigger is configured but remains gated by `ENABLE_COLLECTOR_SCHEDULE`; a scheduled execution has not been claimed as tested.

## Repository variables

Set these under **Settings → Secrets and variables → Actions → Variables**:

| Name | Value |
|---|---|
| `CLOUDFLARE_ACCOUNT_ID` | Account ID for the R2 bucket. |
| `WEBB_SKYFRAME_R2_BUCKET` | `webb-skyframe-bucket`; optional because this is the workflow default. |
| `ENABLE_COLLECTOR_SCHEDULE` | Leave unset or `false` for the first manual run. Set to `true` only after manual publication succeeds. |
| `ENABLE_RETIREMENT_SCHEDULE` | Leave unset or `false` through the increment-7 manual retirement trial. Set to `true` only after the 1000-card limit and recovery path are accepted. |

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

Scheduled runs use the same defaults: try up to five candidates in the current UTC exposure month, then the previous month if no eligible candidate is prepared, with a 10 km Horizons/FITS OBSGEO threshold. The tolerance is compared at MJD-AVG and is recorded in each successful FITS verification result. Each month is bounded to 25 minutes; the preparation job timeout is 90 minutes. The schedule is Monday, Tuesday and Wednesday at 07:00 in `America/Santiago`. GitHub scheduled runs can be delayed, so the manual button remains available. Increment 7 adds retirement and cleanup to the same publication job. The schedule now requires both `ENABLE_COLLECTOR_SCHEDULE` and `ENABLE_RETIREMENT_SCHEDULE`; keep the latter disabled through the first approved retirement trial. See [increment-7 Actions trial](../increment-7/actions-trial.md).

The workflow uses bucket-scoped S3-compatible R2 credentials as described in Cloudflare's [R2 S3 API guide](https://developers.cloudflare.com/r2/get-started/s3/) and the documented [R2 authentication and permissions](https://developers.cloudflare.com/r2/api/tokens/). GitHub documents [environment reviewer approvals](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments) and [workflow artifacts](https://docs.github.com/en/actions/tutorials/store-and-share-data).
