# Card design and observation contract

Build a 1080 × 570 SVG with a dark ground. The references leave roughly 16 px outer margins, a 540 × 538 photo area on the left and two panels about 476 × 260 on the right. Fit the entire monochrome exposure proportionally within the left area. Letterbox as needed. Overlay a dark date band with the middle-exposure UTC date. Put the field-center constellation name over the sky panel and the location caption over the orbital panel. Use English labels, strong contrast, simple vector symbols and system font fallbacks.

| Reference in this checkout | Relationship to reproduce |
|---|---|
| [March](../march_loc.png) | Galaxy field, tilted purple sky footprint and Earth near the bottom of the white orbit |
| [July](../july_loc.png) | Bright filamentary image, single sky map and Earth near the right edge |
| [November](../nov_loc.png) | Dense star field, rotated footprint and Earth above the Sun |
| [July detail](../july_loc_zoom.png) | Same date and orbit as July, with two framed maps and a connector |

All four are illustrative. Keep the existing root paths while the assets live there. The intended permanent asset directory is `docs/mockups/`. Production uses measured positions even when a month label differs from a sketch.

## Compact orbital-panel visual reference

This is the owner-approved local README-card design as of 2026-12-17. The [real Scutum preview](../real-card-tangent-preview.png) shows the current compact render; the measurements below are its reproducible visual contract.

The root Vite playground's compact mode calls `renderOrbit(..., "compact")` in `src/renderer.ts`. In this checkout, `src/card.ts` uses that same compact renderer, and the Worker calls `renderCard`; running `npm run dev` does not publish the working tree to the deployed Worker. If a deployed client or later implementation has a separate renderer, port this contract rather than approximating the appearance, then compare its card capture to the reference before release.

**Earth orbit and month labels.** In SVG coordinates, the annual ellipse has semiaxes `a=355`, `b=132` and center `(520, 340)`. For Earth phase `φ`, its point is `(520 + a cos φ, 340 − b sin φ)`. In compact mode, shift the whole orbital diagram and month labels down by 56 units when `45° ≤ φ ≤ 135°`. Keep January (`Jan` in compact mode) at `(112, 346)`, July at `(930, 346)`, October at `(520, 191)` and April at `(520, 512)`, adding that same vertical shift to each label. Hide a month label when it is within 150 SVG units of the Earth marker.

**Webb orbit.** Draw the illustrative Webb ellipse around L2 with `rx=68`, `ry=9`; therefore the long axis is the local x-axis after rotation. Its angle is a shortest-path, 50/50 blend between the original orientation (perpendicular to the Sun-to-Earth radial vector) and the Earth-orbit tangent direction. Because an ellipse axis has no arrow direction, interpolate modulo 180° and wrap the difference into `[-90°, 90°)`:

```text
alphaOriginal = atan2(-b sin φ, a cos φ) + 90°
tangent       = (-a sin φ, -b cos φ)
alphaTangent  = atan2(tangent.y, tangent.x)
alphaWebb     = alphaOriginal + 0.5 × wrap180(alphaTangent - alphaOriginal)
```

Use `alphaWebb` both to rotate the ellipse and to map the Webb marker phase onto it. `physicalOrbitDiagram` must use the same angle when adapting the measured Webb–L2 vector. This is a display convention only: do not alter the exposure-epoch vectors, physical frames, time basis or measured Sun/Earth/L2/Webb inputs. Keep the compact Webb ellipse orange (`#ff8738`, 5.5-unit stroke); distinguish Webb's position with a cyan (`#5de0ff`) diamond of radius 14.5, without a white outline or a text label beside the marker.

**Pointing and legend.** Draw the projected pointing vector as a purple (`#b56be6`) arrow. In compact SVG units, its tip is 54 units from Webb, the head is 20 units long and 12 units half-width; start the 5-unit purple shaft 16 units from Webb over a 10-unit dark (`#090b10`) underlay. Do not add a white outline. When the projected vector length is below `0.08`, omit the on-orbit arrow and show `⊙` or `⊗` in the legend according to the sign of its depth component.

Retain the original Sun/Earth/Moon/L2 legend column. Place it on the half with fewer orbit bodies below the diagram center (`y=330`): x=28 on the left or x=850 on the right. Put Webb and Pointing in the adjacent inner column (x=180 or x=660 respectively), with text baselines y=552 and y=582 to align with Moon and L2. Keep the existing legend's vertical rows at y=492, 522, 552 and 582; use the cyan diamond for Webb and a purple right-arrow icon for Pointing.

Any production-visible adoption of this design must increment the renderer version and produce the corresponding new card versions/URLs as required by the [architecture](architecture.md). Local preview acceptance is not evidence that a deployed Worker or portfolio has changed.

## Evidence in the checkout

`probar_webb.py` defines `leer_exposicion(ruta, uri)`. It merges primary and SCI headers, checks NRC_IMAGE, position, pointing and SCI validity, and returns a full-resolution Pillow image and metadata dictionary. The driver shuffles public science observations in its fixed 2025-01-01 to 2026-02-01 search interval, samples up to 20, deduplicates product URIs within the run and saves FITS downloads and PNG/JSON pairs in `salida_webb_exp_2`. This harvesting stage records measurements; the separate owner review function `es_apta(metricas)` decides visual eligibility. Its exact rule is now versioned as [`visual-filter-1`](../scripts/visual_eligibility.py): accept when background brightness is at most 45/255, or when brightness is below 90/255 and normalized total jump is at most 0.10. Its Earth-relative estimate subtracts an Astropy Earth barycentric vector at the elapsed midpoint from header Webb XYZ, whose epoch is recorded separately.

`recalcular_metricas_webb.py` imports that reader, opens existing JSON and sibling FITS in `salida_webb`, rebuilds the PNG in memory and atomically replaces only the metrics in the JSON. Other fields, including any pre-existing eligibility decision, can therefore describe an earlier pass. The separate filtering script was not present in this checkout; the owner supplied its exact `es_apta` function, which is retained as the canonical versioned implementation in `scripts/visual_eligibility.py`.

The increment-4 collector applies the owner's separate `es_apta(metricas)` rule after `leer_exposicion`: brightness ≤45 passes directly; brightness from 45 to below 90 passes only when `salto_total` ≤0.10; brightness ≥90 or a missing/non-finite required value fails. `stripesWarning` at `salto_total >= 0.19` remains a descriptive metric and is not itself a rejection when the low-brightness branch passes. F140M-only selection, a 150 MiB ceiling and NRCA3 preference are not part of this visual rule and are not applied. Increment 4 also requires a usable calibrated image, evaluable ASDF/GWCS metadata to map the detector footprint onto the sky, and spacecraft ephemerides to place the orbital illustration; these are technical rendering requirements.

| Scratch keys (within the indicated object) | Future meaning |
|---|---|
| archivo, uri_mast, telescopio, instrumento, detector, filtro, pupila, objetivo_catalogado, programa | product.file, uri, mission, instrument, detector, filter, pupil, target, program. Derive ID from the product basename. |
| exposicion_inicio_utc, instante_medio_usado_utc, exposicion_fin_utc | time.begin, middle, end. Reader uses elapsed midpoint. |
| posicion_webb.xyz_baricentrico_km_del_fits, marco_de_efemerides_del_fits, epoca_de_efemerides_mjd_del_fits, tipo_de_efemerides_del_fits | fitsOrbit.xyz, frame, epochMjd, type. Carry the original time basis separately when verified. |
| xyz_desde_centro_tierra_km_aprox, distancia_al_centro_tierra_km_aprox (in posicion_webb) | Legacy approximate diagnostics. Do not feed these to the common-epoch orbital scene. |
| apuntado_punto_de_referencia.ascension_recta_grados, declinacion_grados, coordenadas_legibles, constelacion | sky.reference and legacy formatted reference label/region. Derive the displayed center and region independently with GWCS. |
| metricas_visuales.fraccion_pixeles_validos, variacion_entre_filas, variacion_entre_columnas | metrics.validFraction, rowVariation, columnVariation |
| salto_entre_filas_vecinas, salto_entre_columnas_vecinas, brillo_mediano_fondo_png, salto_total, revisar_por_franjas (in metricas_visuales) | metrics.rowJump, columnJump, brightness, totalJump, stripesWarning |
| apta_para_readme | Legacy acceptance. Re-evaluate versioned eligibility independently. |

The local FITS, PNG and scratch JSON share the basename `jw09438007001_03103_00002_nrca3_cal`. The FITS identifies an NRC_IMAGE exposure of crowded_l20 from program 09438, with NRCA3/F140M/CLEAR, calibration version 3.0.0 and CRDS context `jwst_1584.pmap`. Its SCI and DQ arrays are both 2048 × 2048. Applying the documented mask and stretch to SCI reproduced all 4,194,304 pixels of the supplied 8-bit grayscale PNG in detector row order. The valid fraction rounds to 0.9850. This full-resolution pair provides a regression reference for increment 4, before the planned reduction to 1024 pixels.

The JSON records an elapsed midpoint of 2025-09-17T06:06:28.396 UTC, reference point (276.872660806°, −11.480048777°) in Scutum, brightness 5.0 and total jump 0.146, which passes the visual filter. The FITS supplies EXPMID = 60935.25449532407 MJD. Its separate EPH_TIME has the same numeric value, with REFFRAME = EME2000 and EPH_TYPE = Definitive. Verification of the ephemeris time scale, evaluation of the calibrated WCS center and corners, and acquisition of the sky subset and exact-epoch Horizons state remain part of the integration increment.

## Preload field dictionary

A published observation resolves every required (R) field and resource below. Optional (O) values may be null or absent. Finite JSON numbers only. Ordered pairs and triples are arrays. Immutable resource keys are resolved by the host against the selected manifest before calling the renderer. Record the exact producer versions and digests used to rebuild a bundle.

| Field | Type, units and requirement | Source → consumer |
|---|---|---|
| observation.versions.data / filter | R strings for input-data and filter revisions | collector → observation validation and provenance |
| catalog-entry.versions.schema / data / render / filter / catalog | R strings for schema, input data, renderer design, filter and catalog generation | catalog builder → manifest and Worker validation. Renderer and catalog versions do not belong to observation inputs. |
| product.id / uri / file / program / mission / instrument | R strings, program preserves leading zeros | MAST and FITS → registry, attribution and labels |
| product.target / detector / filter / pupil | O strings | FITS → alt and provenance |
| provenance | R object with source revision or digest, processor versions and credit string, O program/team/DOI links | archive and collector → audit and credits |
| time.begin / middle / end / method | R ISO UTC strings ending Z and method string | headers and Astropy → date, epoch and reproducibility |
| fitsOrbit.xyz / frame / epochMjd / epochScale / type | O km triple, string, MJD days, string, string | JWST_X/Y/Z, REFFRAME, EPH_TIME, documented scale and EPH_TYPE → independent barycentric provenance |
| image.key / format / size / sourceSize / mapping / stretch | R key, MIME, [width,height] pairs in pixels, mapping and algorithm revision strings | SCI, DQ and Pillow → raster embedding and WCS validation |
| metrics.validFraction / rowVariation / columnVariation / rowJump / columnJump / totalJump | R measurement slots, dimensionless numbers (null for undefined profile scores) | native SCI background → filter and audit |
| metrics.brightness / stripesWarning / accepted | R median uint8 intensity (nullable in outcomes), nullable boolean, boolean | normalized PNG and filter → registry and audit |
| sky.center / corners / reference | R pair, R four perimeter-ordered pairs, O RA_REF/DEC_REF pair, ICRS degrees | calibrated GWCS and headers → sky projection, pointing, cross-check |
| sky.region / abbreviation / figureKey / starsKey | R strings | official field-center region lookup, audited line and magnitude catalogs → title, overview and credits |
| sky.detail.center / size / corners | R ICRS pair, [width,height] angular degrees, four ICRS pairs | tangent-plane fit and inverse transform → detail and overview outline |
| sky.detail.stars / segments | R arrays, optionally empty. Stars [RA°,Dec°,apparent magnitude], segments [[RA°,Dec°],[RA°,Dec°]] | catalog subset → detail. Record magnitude band in catalog metadata. |
| orbit.epochJdTdb / source / frame / unit | R number (JD TDB) and strings | converted middle and checked Horizons response → orbital scene validation |
| orbit.sun / earth / moon / webb / l2 / l2Method | R heliocentric km triples in ecliptic J2000 and method string | common-epoch geometric vectors and approximation → marker anchors |
| orbit.scene | R image-midpoint Sun, Earth, Moon, Webb, L2 and pointing vectors plus camera basis/reference epoch | same-epoch Horizons response, except the fixed camera reference → marker positions and pointing glyph |

**Illustrative synthetic preload.** Every value below is a fixture value, including times, positions, credits and resource identifiers. The keys illustrate references within a synthetic bundle.

```json
{
  "versions": {"data":"fixture-1","filter":"1"},
  "product": {"id":"toy-a","uri":"fixture:toy-a","file":"toy-a_cal.fits","program":"00000","mission":"JWST","instrument":"NIRCAM","target":null,"detector":null,"filter":null,"pupil":null},
  "provenance":{"sourceRevision":"toy-a-1","processors":{"generator":"fixture-1"},"credit":"Synthetic demonstration"},
  "time":{"begin":"2025-01-01T00:00:00Z","middle":"2025-01-01T00:01:00Z","end":"2025-01-01T00:02:00Z","method":"elapsed-midpoint"},
  "fitsOrbit":null,
  "image":{"key":"photos/toy-a.png","format":"image/png","size":[256,256],"sourceSize":[512,512],"mapping":"full-frame-unflipped","stretch":"p1-p99.7-asinh10-v1"},
  "metrics":{"validFraction":1,"rowVariation":0.1,"columnVariation":0.1,"rowJump":0.01,"columnJump":0.02,"totalJump":0.03,"brightness":32,"stripesWarning":false,"accepted":true},
  "sky":{"center":[0,0],"corners":[[0.05,0.05],[359.95,0.05],[359.95,-0.05],[0.05,-0.05]],"reference":null,"region":"Fixture region","abbreviation":"Toy","figureKey":"sky/toy-1/figure","starsKey":"sky/toy-1/stars","detail":{"center":[0,0],"size":[0.36,0.3],"corners":[[0.18,0.15],[359.82,0.15],[359.82,-0.15],[0.18,-0.15]],"stars":[],"segments":[]}},
  "orbit":{"epochJdTdb":2460676.501495,"source":"synthetic","frame":"heliocentric-ecliptic-J2000","unit":"km","sun":[0,0,0],"earth":[150000000,0,0],"moon":[150380000,0,0],"l2":[151500000,0,0],"l2Method":"radial-1500000-km","webb":[151510000,100000,30000],"basis":[[1,0,0],[0,1,0],[0,0,1]],"pointing":[1,0,0],"tracks":{"earth":"orbits/toy-1/year","moon":"orbits/toy-1/lunation","webb":"orbits/toy-1/half-year"}}
}
```

The renderer version belongs to each catalog entry, not to the resolved observation. Legacy observation JSON may still contain `versions.render` or `versions.catalog`; readers ignore those fields when determining card identity. A renderer upgrade changes the catalog entry's renderer version and card URL while preserving every observation, photo, sky and orbit object key and digest. New observation bundles omit renderer and catalog versions.

## Time, image and sky construction

Prefer valid MJD-MID, then EXPMID in the product's documented time system, converting to UTC. Check finiteness, begin ≤ middle ≤ end and header semantics. Otherwise compute begin + half the elapsed interval with a time library and record the method. Preserve original header values and time keys for audit. EPH_TIME has its own epoch and scale, to be verified from the applicable product definition. [JWST time definitions](https://jwst-docs.stsci.edu/accessing-jwst-data/jwst-science-data-overview/jwst-etc-time-definitions)

Evaluate model.meta.wcs on the calibrated detector grid, x = column, y = SCI row, zero-based pixel centers. For width W and height H use ((W−1)/2,(H−1)/2) and the ordered boundary vertices (−0.5,−0.5), (W−0.5,−0.5), (W−0.5,H−0.5), (−0.5,H−0.5) subject to the calibrated bounding box. Validate finite support there and record actual bounds if a valid subregion is used. No implicit FITS display flip. Full-frame reduction preserves angular footprint. For any future crop/flip, store the explicit displayed-to-detector transform and recompute displayed center and corners. [JWST calibrated WCS](https://jwst-pipeline.readthedocs.io/en/stable/jwst/assign_wcs/main.html)

Classify the center by the official constellation region and record the boundary implementation/version. The conventional stick figure is a separate dataset. Shared sky resources carry immutable key, release/digest, source file and upstream attribution/license, frame/equinox, epoch, magnitude band and any coordinate conversion. Store stars as ICRS RA/Dec degrees and magnitude, and stick edges as ordered sky endpoints or stable star ID pairs. Normalize RA to [0,360), Dec to [−90,90]. Convert source longitudes explicitly.

**Chosen sources for increment 4 (audited 2026-11-26):** use [HYG v4.1](https://github.com/astronexus/HYG-Database/tree/main/hyg/CURRENT) for reference stars, filtered to visual magnitude ≤6.0, and use the `constellations.lines.json` dataset from [d3-celestial](https://github.com/ofrohn/d3-celestial) for constellation figures. HYG's owner licenses v4.1 under CC BY-SA 4.0; include attribution and license, and apply CC BY-SA 4.0 to the filtered/adapted star data. HYG records RA/Dec for epoch 2000.0 and apparent visual magnitude; convert RA hours to ICRS degrees, keep Dec in degrees, exclude the Sun (`dist=0`), and preserve a stable source row ID. The d3-celestial lines are distributed with a BSD 3-Clause notice and attributed in that project's data README to the IAU constellation material with the author's modifications. Pin both datasets to commits and retain their source notices. [HYG licence and format](https://github.com/astronexus/HYG-Database/blob/main/README.md) · [HYG v4.1 data](https://github.com/astronexus/HYG-Database/blob/main/hyg/CURRENT/hygdata_v41.csv) · [d3-celestial data sources](https://github.com/ofrohn/d3-celestial/blob/master/readme.md) · [d3-celestial licence](https://github.com/ofrohn/d3-celestial/blob/master/LICENSE)

Do not use d3-celestial's `stars.6.json` as the redistributed star source: its README attributes that file to XHIP/VizieR V/137D, while CDS terms say each dataset's specific licence governs use, require citation, and do not make commercial or general redistribution rights clear. Likewise, do not bundle VI/49 boundary tables/geometry: the CDS terms require checking dataset-specific rights, which were not stated in the accessible VI/49 catalogue ReadMe. Instead classify the FITS field center with `astropy.coordinates.get_constellation`, which implements the 88 IAU regions by precessing to B1875 and applying the Roman (1987) Delporte table. Bundle only the resulting region name/abbreviation and record Astropy version/method; keep the table inside the pinned Astropy dependency and cite Roman (1987) and Astropy. [CDS legal terms](https://cds.unistra.fr/legals/) · [VI/49 ReadMe](https://cdsarc.cds.unistra.fr/viz-bin/ReadMe/VI/49?format=html&tex=true) · [Astropy classifier contract](https://docs.astropy.org/en/stable/api/astropy.coordinates.get_constellation.html) · [IAU constellation reference](https://iauarchive.eso.org/public/themes/constellations/)

The reproducible source audit, pinned revisions, downloaded notices, validation and SHA-256 digests are recorded in [increment 4 source evidence](evidence/increment-4/sky-sources/README.md). At ingest, produce immutable per-release subsets and include their digests and provenance in the bundle. Record source revision, retrieval date, frame/equinox, magnitude system, transformations, attribution and applicable data licence. The renderer receives only these resolved local resources and never fetches catalogs. [D3 geographic paths](https://d3js.org/d3-geo/path)

## Renderer interface review for increment 4

The headless shared entry point already exists as `renderCard(scene, details, photoDataUrl, sky, skyDisplay?)` in `src/card.ts`; the Worker calls the same function from `worker/src/index.ts`. It performs no fetches and returns the complete card SVG. `renderSkyPanel` accepts geometry and catalog arrays through `SkyPanelScene` plus optional display labels, and the orbital renderer returns SVG from a `Scene`. This is a proven synthetic-fixture seam, not yet the real-data contract.

The production caller should keep the one `renderCard` entry point but pass a single resolved-card input assembled by the host before rendering. That input must carry: observation/display metadata and credits; photo bytes, MIME, source/output dimensions and detector-to-image mapping; the calibrated sky center/footprint, region, versioned line/star subsets and detail window; and the exposure-epoch orbital vectors, camera basis and pointing direction. The host validates the manifest and resolves resource keys. The renderer receives no bucket keys, network clients or unresolved external resources. It embeds the validated raster and returns one complete SVG.

**Gaps found in the current implementation:**

- `CardDetails` is fixture-oriented (`variant`, `seed`) and has no provenance/credit, constellation, exposure time basis or version data. `photoDataUrl` is an unchecked string rather than validated photo bytes plus MIME/dimensions/mapping.
- `SkyFixture` is explicitly synthetic and contains fixture-only labels/tags. `SkyPanelScene` now exposes the required geometry independently, and `skyDisplay` can provide the field-region heading and coordinate caption. The real resolved sky data still needs source release/digest, magnitude band, attribution, region and validated WCS-derived footprint. The full card description and other fixture-only labels still need to become data-driven.
- The synthetic `Scene` includes illustrative arrays, but the real card adapts exposure-epoch physical vectors to the compact renderer's marker controls. The compact renderer keeps its schematic curves and does not consume physical temporal tracks. The version-2 real orbit contract therefore excludes those arrays and requires only the instantaneous state plus camera basis and pointing.
- The standalone card slices the orbit SVG and nests its children, while several orbit text styles are supplied by `src/style.css` selectors. A self-contained card must carry those styles inside the SVG or inline them; it cannot depend on the playground page stylesheet.
- TypeScript interfaces do not validate runtime bundle values. Before calling the renderer, the real host must reject malformed keys, wrong tuple lengths, non-finite coordinates, invalid photo MIME/bytes and inconsistent dimensions, and must withhold scenes with missing required data.

Keep the existing synthetic `renderCard` call working for playground and Worker fixtures while introducing the resolved production input through an explicit adapter or overload. Do not make the renderer load FITS files, interpret archive headers, query Horizons, resolve buckets, or choose catalog revisions. This keeps renderer output deterministic from fully resolved inputs and lets the production card use the same composition as both existing synthetic clients.

Construct the north-up, east-left gnomonic detail window at field center. Use local east/north axes and fix the roll convention at a pole using the recorded central RA. Fit the footprint's projected width and height to about one third of the detail rectangle on its limiting axis, preserving panel aspect. Record center, angular spans through center and inverse-projected screen corners in top-left clockwise order. Clip great-circle line segments against the window even when both endpoints are outside. Draw only catalog stars. A sparse detail may legitimately show just the field and scale bar.

First fit a hypothetical single overview around the union of the stick figure and field. Use a spherical projection centered on that union (e.g. stereographic), with local north up and east left. Project edges on the sphere across RA zero, resampling as needed. Measure the shorter side of the minimum-area oriented bounding rectangle of the projected field. At a proposed reference width of **540 CSS px** (half the SVG base), use single-map true scale if that side is ≥12 display pixels. This configurable visual cutoff belongs to the render version. A static GitHub SVG makes one decision per exposure and layout.

Otherwise fit the overview to the figure, footprint and detail-window outline on the left, link left to right and draw the aligned detail on the right. Use the actual inverse-projected window polygon for the outline and the detector polygon for the purple fill. When subpixel, add a distinct locator labeled as symbolic. Compute the scale bar from inverse projection at its drawn location. Include outside-figure targets in the fit. Test wrap and polar geometry in spherical coordinates.

For a real card whose target detector footprint is much smaller than the constellation, keep the established two-panel composition: show only the target constellation stick figure and white stellar vertices in the overview, then a moderate five-degree local reference view centered between the pointing and nearest figure vertex. The single purple outline in the overview selects this detail window. In the local view, put a separate adjustable symbolic square at the real pointing center and label it “not to scale”; preserve the exact detector WCS footprint in resolved inputs. Tune the overview multiplier and local symbolic-square size in `src/real-card-presentation.ts`. Do not enlarge the sky view to detector scale or add contextual catalog stars without a design decision. For the lower panel, call the increment 1 compact renderer unchanged and adapt the resolved exposure-time Earth, Moon, Webb and field-pointing vectors to its phase and direction controls. This deliberately moves the existing markers without redrawing its schematic curves or changing its composition. Preserve the full Horizons vectors and time-tagged tracks in the offline bundle for later track rendering.

## Orbital scene

At the chosen local exposure midpoint convert `MJD-AVG` from UTC to TDB. Do not use the JWST `TDB-MID` value as the spacecraft query epoch: that header value includes the barycentric correction (`BARTDELT`). Request geometric Horizons vectors (no light-time or aberration correction), Sun center, J2000 ecliptic axes, km and km/s, Earth center, Moon center and spacecraft at the identical epoch. Check returned target, center, axes, timescale, units, coverage and epochs. Store a zero Sun and approximate L2 = earth + 1,500,000 km × normalize(earth). Label this radial estimate. Preserve the independent barycentric header record. Rotate the field's ICRS unit vector into J2000 ecliptic axes with a documented rotation only, without observer translation or parallax. Missing spacecraft coverage leaves a technical omission. [JWST orbit](https://jwst-docs.stsci.edu/jwst-observatory-characteristics/jwst-orbit) · [Horizons API](https://ssd-api.jpl.nasa.gov/doc/horizons.html)

For real calibrated JWST images, use `meta.wcs` from the FITS ASDF extension through GWCS. The header FITS WCS is only a simpler representation and does not encode all transformations in the image pipeline. Preserve both the pixel center and the top-left clockwise detector corners from the GWCS result. The reproducible tool pins and a real FITS/Horizons check are recorded in the increment 4 evidence.

The first real preload is retained under [`docs/evidence/increment-4/real-bundle/`](evidence/increment-4/real-bundle/). Its offline renderer consumes the resolved observation, sky, orbit and reduced-raster files only. The Horizons response snapshot preserves the requested JD TDB values and geometric vectors; rebuild with the `--offline` flag after acquiring the local FITS, PNG regression reference and audited source files. The version-2 orbit bundle stores only Earth, Moon and Webb at the exposure epoch and Earth at the fixed 2025-07-01 camera reference. Earlier version-1 bundles may retain unused temporal samples for provenance and are not rewritten in place.

The current real-card renderer does not consume historical orbital series. New resolved-orbit-2 bundles therefore store only exact exposure-epoch states (Earth, Moon, Webb) and the fixed camera-reference Earth state. The earlier shared-series design is retired for this renderer; old resolved-orbit-1 bundles remain readable for compatibility, but their track arrays are ignored.

For the current compact real-card diagram, keep its established schematic curves and use resolved image-midpoint vectors only to position Earth, Moon and Webb markers and the field-pointing indicator. Use a fixed camera orientation based on the accepted July 1 2025 Earth reference. Curves and distances in that compact panel remain illustrative; do not query or persist temporal Horizons tracks for them.

Project the unit pointing vector onto U,V. A triangle indicates direction with illustrative opening angle. When projected length falls below a documented render tolerance, use dot/cross toward/away according to its signed component on U × V. Move labels or offset icons with leaders on conjunctions and near edges, reserve margins or provide local detail. Keep true marker anchors on their tracks. Real Moon and Webb phases come from vectors.

The host resolves photo and shared keys into a scene before rendering. The pure renderer returns one script-free self-contained SVG with embedded PNG, vector shapes, title/description and text, with no external fonts or fetches. In HTML provide descriptive alt (date, field, detector/filter where known), accessible Next and status feedback. Validate size, MIME, keyboard interaction, proxy display and mobile legibility using the [increment checks](increments.md).
