# Compact orbit correction: catalog publication and activation evidence

**Status at catalog activation:** the new immutable manifest was activated in R2 after deploying the updated Worker. At that checkpoint, `/github/next` had not been called and the current GitHub profile SVG remained unchanged. The visitor flow was subsequently exercised and is recorded below.

## Input and output

- Baseline generation: `published-increment-6-actions-49490598178` (812 active entries).
- Baseline pointer SHA-256: `a0b9d7227af5e4fb39b16cca93986a4277d89dc881caeb90b7a88cd2564e8d2f`.
- New generation: `published-render-20261217-v2-catalog-only`.
- Renderer version: `real-card-2`.
- Staged manifest: `catalog/b2c27574f22e1ca79295c75286180809e6b3e5a886896774cc2354f47cf17e86.json` (1,536,409 bytes).
- Manifest SHA-256: `b2c27574f22e1ca79295c75286180809e6b3e5a886896774cc2354f47cf17e86`.

The source and staged manifests were compared by entry ID: 812/812 card versions changed, and 0 dependency object keys or digests changed. The preparation receipt reports zero new entries, zero new objects, and 812 re-versioned entries. This is a catalog-only renderer version change; it does not read or rewrite the 812 observation documents or any images.

## Checks and observed results

- The migration test suite passed (2 tests); Python retention tests passed (4 tests); Python compilation passed.
- Worker tests passed (26 tests), and `npx tsc --noEmit` passed.
- `publish-increment-6-catalog.ps1 -StageOnly` verified the manifest in R2 by size and SHA-256, then re-read the live pointer. The pointer still had the baseline generation and SHA-256 above; publication reported `pointerUnchanged: true` and `pointerSwitched: false`.
- A separate local-store `StageOnly` run passed and independently confirmed the pointer remained byte-for-byte unchanged.
- The isolated local full-publication test passed with zero retirement candidates and verified the cleanup status is `complete`, with zero candidates/deletions.

## Worker deployment verification

- Deployed `webb-skyframe-github-card` version `f409af65-ee8e-4276-acbb-e93c527698e3`.
- `GET /api/random`: HTTP 200, JSON response with a versioned card URL.
- `GET` of that returned card URL: HTTP 200, `image/svg+xml`, 390,664 bytes, immutable cache headers and a content-derived ETag.
- `GET /github/current.svg`: HTTP 200, `image/svg+xml`, 832,625 bytes, `no-store` cache headers.

## Catalog activation

After confirming the Worker worked with the baseline catalog, the pointer was switched to the staged generation. The first publisher invocation wrote and read back the pointer but returned an error while starting increment-7 cleanup: it tried to import `boto3` even though this catalog had no resources to retire. The pointer was verified active, and the publisher was hardened so an empty retirement receipt writes a complete zero-candidate status without AWS credentials. A local full-publication test passed, then a safe idempotent remote retry completed successfully.

- Active generation: `published-render-20261217-v2-catalog-only`.
- Active manifest: `catalog/b2c27574f22e1ca79295c75286180809e6b3e5a886896774cc2354f47cf17e86.json`, SHA-256 `b2c27574f22e1ca79295c75286180809e6b3e5a886896774cc2354f47cf17e86`.
- Active pointer SHA-256: `949998bff813268a161a17375a2b7f368f33505b3295964dbaa98344bcb1a4c4`.
- Publisher result: `PASS`; 812 entries, 0 new data objects, 4 metadata objects read-checked (1,537,535 bytes), pointer published last, 0-second cleanup grace.
- Cleanup status: `complete`; zero candidates and zero deletions. The existing retired card listed in the manifest is historical; this new generation retired no entries.
- After activation, `/api/random` returned HTTP 200 with a card URL whose ID/version matched the active local manifest. Fetching that URL returned HTTP 200 (`image/svg+xml`, 839,216 bytes, content-derived ETag).
- At the activation checkpoint, `/github/current.svg` remained HTTP 200 with its pre-activation ETag unchanged; `/github/next` had not yet been called. The subsequent profile refresh is recorded below.

## Visitor experience verification (2026-12-17)

The deployed GitHub profile and both deployed portfolio languages were exercised in isolated Chrome 159.0.8154.59:

- **GitHub:** clicking the profile README's “Explore another Webb observation” link called `/github/next`, which returned HTTP 302 to `https://github.com/sebastianolmos`. The browser returned to the profile and loaded the image through GitHub Camo at 1080×570; the Camo request returned HTTP 200 with the refreshed 817,274-byte SVG. A direct subsequent `GET /github/current.svg` returned HTTP 200, `image/svg+xml`, 817,274 bytes, ETag `"805b7377a483fc6c16366300c0cb5ffe"` and SHA-256 `e4b273c9d688440b6f173ac7942cbcf5ec113d6151027ffcc8c081c5f6b6582a`. The SVG contains its embedded PNG and the April/October labels and Pointing marker from the compact design.
- **Spanish portfolio:** clicked “Siguiente”; the image changed from the static initial card to `jw06565002001_02101_00001_nrcalong_cal`, version `1157cd3906260113b35c8e800587140cbbce60b26401220e25fe126d14433b8d`. Its versioned SVG loaded successfully at 1080×570 and the accessible status remained clear.
- **English portfolio:** clicked “Next”; the image changed from the static initial card to `jw01783001001_03103_00002_nrca2_cal`, version `4e7382fff13340fc8d812e129afba4c575085204551244400d772ea644ad1017`. Its versioned SVG loaded successfully at 1080×570 and the accessible status remained clear.

The portfolio interactions used their deployed localized buttons and each tab loaded its own returned versioned card. No visitor-facing link, button or Worker route changes were needed.

## Acceptance evidence (step 7)

### Local playground captures

Ran `npm run dev -- --host 127.0.0.1` from the repository root (Vite 7.3.8, Node.js 26.13.1) and captured the playground at 1600×1000 in Chrome 159.0.8154.59. Both images use the default synthetic April preset (Earth 270°, Moon 128°, Webb 228°, pointing longitude 52° and latitude 18°); the files differ only by preview mode. The Vite source is commit `021ffea89dc746c7282438f3afc8e9560e11ea90`.

![Large orbital playground view](playground-large.png)

![README-size compact orbital playground view](playground-compact.png)

Capture SHA-256: large `db23b37ac83cd7854056e126f9f3d45d6595f92490f3786de418a12dcfb3ae07`; compact `6cbfcfb9f05883770277479c362cd79d5c2ae8c9ebe9e4c61f315ff33f0735e0`.

### Real-card output

The [real Scutum card capture](real-bundle/real-card.png), [SVG output](real-bundle/real-card.svg) and [render receipt](real-bundle/render-receipt.json) are from the isolated, network-disabled bundle for `jw09438007001_03103_00002_nrca3_cal`. The receipt records SVG SHA-256 `2dd0e1e7c32724e83f413f32f892a222f1667b0116c307c94ec80de770b38e22` and PNG SHA-256 `6c3b7d63105d20a4f73d93dc6698e2c414dc18d05bb44f9fca83ac7f607dc65c`. This standalone fixture's observation metadata declares render `real-card-1` and catalog `local-evidence-only`; it is not a production catalog card. Production used renderer `real-card-2`, active generation `published-render-20261217-v2-catalog-only`, manifest SHA-256 `b2c27574f22e1ca79295c75286180809e6b3e5a886896774cc2354f47cf17e86`, and Worker version `f409af65-ee8e-4276-acbb-e93c527698e3`.

### Production route results before and after Next

At 2026-12-17 17:33:18 UTC, read `/github/current.svg`, requested `/github/next` without following its redirect, then read the current SVG again:

| Request | Result |
|---|---|
| `/github/current.svg` before | HTTP 200, 817,274 bytes; ETag `"805b7377a483fc6c16366300c0cb5ffe"`; SHA-256 `e4b273c9d688440b6f173ac7942cbcf5ec113d6151027ffcc8c081c5f6b6582a`. |
| `/github/next` | HTTP 302 to `https://github.com/sebastianolmos`, `Cache-Control: no-store`. |
| `/github/current.svg` after | HTTP 200, 721,306 bytes; ETag `"98a47b6a72ab8e6eb9d8061a6b5d7359"`; SHA-256 `bb7511ceb6bc5ff63865dc0b3e14047548b8724fd3fa03e047b0cd629a923dfd`. |

Both current SVG responses contained the embedded PNG and the April/October labels and Pointing marker. The changed ETag and digest confirm that Next replaced the durable card. This endpoint exposes the content ETag, not the catalog entry's `cardVersion`.

As a versioned-card check against that active catalog, `/api/random` returned HTTP 200 for `jw01247341001_03101_00001_nrcb1_cal`, card version `5380fa71580a47f7bef7ce56dced134b6bf8c9156d2d9d0e851566bdb3913551`; fetching its returned versioned URL returned HTTP 200 `image/svg+xml`, 213,358 bytes, with an ETag matching that card version.

## Reproduction

Preparation reads the active pointer and manifest, then produces the local migration package without fetching observation JSON:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\prepare_render_version_catalog.ps1 -Generation published-render-20261217-v2-catalog-only -RenderVersion real-card-2
```

After reviewing the receipt, stage the immutable manifest without switching the pointer:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\publish-increment-6-catalog.ps1 -PackageDirectory downloads\increment-6\catalog-published-render-20261217-v2-catalog-only -ConfirmRemoteWrite -SkipExistingDependencyReadback -StageOnly
```

After the updated Worker is deployed and verified, activation requires explicit approval because it changes the catalog used by production requests:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\publish-increment-6-catalog.ps1 -PackageDirectory downloads\increment-6\catalog-published-render-20261217-v2-catalog-only -ConfirmWorkerManifestLimitDeployed -ConfirmRemoteWrite -SkipExistingDependencyReadback
```

The verified post-activation sample was `jw02738001002_08101_00002_nrcblong_cal`, card version `8cca29c2e3a2f9003fc7323dd0a873b226948f7c16a612c28481b946f2a3de51`. No production photographs, FITS files, or observation dependencies were changed.
