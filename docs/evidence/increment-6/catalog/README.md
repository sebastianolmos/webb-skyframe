# Increment 6 catalog generation preparation

The owner-approved local samples are packaged as a content-addressed catalog generation. Only four assets are staged for each new sample: `photo-1024.png`, `observation.json`, `sky.json`, and `orbit.json`. Card previews, FITS files, licenses, Horizons query snapshots and render receipts are not copied into the generation package.

## Prepared generation

The local builder completed on 2026-11-30 with:

- 801 latest `owner-approved` increment-6 samples and no pending review rows;
- six entries carried forward from the active increment-5 demo catalog, for 807 total entries;
- 3,204 new content-addressed dependency objects, exactly four per increment-6 sample;
- 492,517,546 bytes of new image/JSON objects;
- 496,492,326 bytes referenced by all 3,228 active dependency keys, including the six already-published demo entries;
- a 1,469,136-byte manifest with SHA-256 `ab549206f847ec5ecf314b5b9e298b28ff410bd5e882bc67eec8f47b3772c1eb`.

The package is under the ignored local directory `downloads/increment-6/catalog-published-increment-6-20261130t230212z/`. Its `preparation-receipt.json` records every staged key, byte count and digest; `published.json` points to the immutable manifest. The build checks each source bundle's recorded hashes for the four published resources, `visual-filter-1` approval, image dimensions, resolved sky inputs, instant-only `resolved-orbit-2`, unique product IDs and the retained demo manifest digest.

Rebuild from the repository root with the same generation ID to verify/recreate the exact same package:

```powershell
.venv\Scripts\python.exe scripts/prepare-increment-6-catalog.py --generation published-increment-6-20261130t230212z
```

The Worker previously capped manifests at 1,000,000 bytes, below this generation's manifest size. `worker/src/catalog.ts` now permits up to 4,000,000 bytes. Deploy that Worker change before changing the remote catalog pointer.

## Remote publication

`scripts/publish-increment-6-catalog.ps1` is prepared to upload the four resources for each new entry, read them back by digest, verify the six existing demo entries, upload/read back the immutable manifest, and replace `catalog/published.json` last. It checks the live pointer against the exact base pointer digest recorded in the package and refuses a changed baseline. The command requires both `-ConfirmWorkerManifestLimitDeployed` and `-ConfirmRemoteWrite`.

The Worker must be deployed first from `worker/`:

```powershell
npm.cmd run deploy
```

Then, after reviewing the receipt and authorizing the remote write, publish this generation from the repository root:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\publish-increment-6-catalog.ps1 -PackageDirectory .\downloads\increment-6\catalog-published-increment-6-20261130t230212z -ConfirmWorkerManifestLimitDeployed -ConfirmRemoteWrite
```

**Deployment attempt on 2026-11-30:** `npm.cmd run deploy` used Wrangler 4.168.0. The first attempt was blocked by the local sandbox before contacting Cloudflare. Two authorized retries reached Cloudflare but failed with HTTP 503 `no healthy upstream` / connection reset: GET `/accounts/.../workers/services/webb-skyframe-github-card` (Ray IDs `a62d9b7f9fa492cf-SCL` and `a62d9e09e8bc3185-SCL`) and POST `/accounts/.../workers/scripts/webb-skyframe-github-card/versions` (`a62d9cc56d5e950c-SCL`). No successful deployment receipt was returned, so treat the deployed Worker as unchanged. The R2 publisher was not run; the current `catalog/published.json` pointer remains untouched. Retry deployment when the Cloudflare API is reachable, then run the guarded publisher. Full cross-runner publication locking and scheduled ingest remain later increment-6 work.

## Production publication verification

The owner subsequently deployed the manifest-limit update and ran the guarded publisher on 2026-12-01. Its final receipt was:

- `result: PASS`; generation `published-increment-6-20261130t230212z`; 807 entries;
- 3,204 new data objects read-back checked; 3,230 total remote objects checked (the 24 carried-forward demo resources, manifest and pointer are included);
- 497,961,757 total read-checked bytes; `pointerPublishedLast: true`;
- `resumedAlreadyPublishedGeneration: false`.

Public read-only smoke checks at 2026-12-01 10:40 UTC then confirmed:

| Request | Result |
|---|---|
| `GET /api/random` | HTTP 200, `Cache-Control: no-store`; returned increment-6 ID `jw02739012001_02105_00002_nrcalong_cal` from April 2023 and a versioned card URL. |
| `GET /cards/d934f1cd440be27d8e01dfffde91c1d4a2bbe87a7892862b49f651a058c0766a/jw02739012001_02105_00002_nrcalong_cal.svg` | HTTP 200, `image/svg+xml`, 684,445-byte complete card, one-day immutable cache headers and matching ETag. |

The selection request proves the live Worker accepted the 1,469,136-byte manifest. The card response proves it resolved the four resource objects and rendered a real increment-6 entry. These checks were read-only; `/github/next` was not called. The existing six demo entries remain in the generation. Scheduled ingest, cross-runner writer locking, interruption recovery and late-release/revision handling are still outstanding increment-6 work.
