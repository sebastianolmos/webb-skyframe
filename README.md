# Webb Skyframe

Explore the sky one James Webb Space Telescope observation at a time. Each card pairs a real infrared image from Webb's NIRCam camera with a map of the constellation it was pointing at and a diagram of where the telescope was halfway through the exposure.

[Explore the cards on my portfolio](https://solmos.dev/en/projects/webb-skyframe/) · [Change the shared card on my GitHub profile](https://github.com/sebastianolmos)

![A monochrome NIRCam exposure beside a map of Scutum and an updated diagram showing Webb's position and pointing direction](docs/evidence/compact-orbit-correction/real-bundle/real-card.png)

*Scutum, September 17, 2025. Webb observed this field through the F140M filter for program 09438. The purple square marks the center of the observed field. The orbital diagram uses positions from the time of the exposure and illustrative distances.*

## What happens when you click Next?

Nathan Farlow's playable Pokémon README inspired me to build something interactive on my own GitHub profile. I wanted a visitor to be able to change the image with a click, without a commit or a GitHub Actions run for each request. [Nathan's write-up](https://farlow.dev/2025/05/19/pokemon-on-github-profile)

- **On GitHub**, everyone sees the same card. The README embeds an image at a fixed URL. **Next** sends the visitor to a Cloudflare Worker, which picks another observation, renders a complete SVG, saves it at that URL and redirects back to the profile. If rendering fails, the previous card stays available.
- **On the portfolio**, each tab explores the same catalog independently. **Next** asks the Worker for a random observation, excluding the one on screen when alternatives exist. The tab loads the new SVG before replacing the image and its description.

## Where the cards come from

A Python collector reads public, calibrated NIRCam exposures from MAST. It converts the detector measurements into a grayscale image, maps the detector's center and corners to sky coordinates, and uses JPL Horizons to place Webb at the exposure midpoint. A GitHub Actions workflow prepares a preview for review. Once approved, it publishes the image and observation data to private Cloudflare R2 storage, then updates the catalog.

When a visitor requests a card, the Worker reads those prepared files and uses the same TypeScript renderer for both sites. The resulting SVG includes the photograph, so a visitor can browse even while the astronomy services are offline.

<!-- When the project post is published, insert its Markdown link here: How I built Webb Skyframe. -->

## Stack and services

| Component | Technologies and role |
| --- | --- |
| Astronomy data | MAST supplies calibrated Webb exposures. JPL Horizons supplies positions for Webb, Earth and the Moon. |
| Science processing | Python uses Astroquery to query the astronomy services, Astropy and GWCS to read FITS files and map detector pixels onto the sky, and NumPy and Pillow to produce grayscale previews. |
| Card rendering and delivery | A Cloudflare Worker runs the shared TypeScript renderer and serves each card as an SVG with an embedded PNG. Cloudflare R2 stores the catalog, prepared inputs and current GitHub card. |
| Catalog updates | GitHub Actions prepares candidates for review and publishes approved observations. |
| Portfolio | A Hugo shortcode displays the card. Browser JavaScript handles selection and image loading within each tab. |

## Run locally

From the repository root, start the interactive orbit playground with Node.js and npm:

```sh
npm ci
npm run dev
```

Open the local URL printed by Vite and move the controls to explore how the orbital diagram represents position and pointing. The playground uses synthetic data and runs without cloud credentials.

To render the **real Scutum card** shown above from the included data, run `npm run render:real-card`. This writes `real-card.svg` and `real-card.png` in the [sample directory](docs/evidence/increment-4/real-bundle/). The PNG capture requires Chrome or Chromium. Set `BROWSER_BIN` to its executable if needed.

For the service tests, run `npm ci` and `npm test -- --run` from `worker/`. The [architecture](docs/architecture.md), [card design](docs/card-design.md) and [implementation and verification notes](docs/increments.md) cover the HTTP routes, science inputs and publication checks.

## Credits and license

Webb Skyframe is an independent project by Sebastian Olmos. Original code and documentation are [MIT licensed](LICENSE). Observations are credited to NASA/ESA/CSA, the observing teams and MAST at STScI. Spacecraft positions come from JPL Horizons. Images and sky catalogs retain their source terms. [Sample observation and credits](docs/evidence/increment-4/real-bundle/observation.json) · [Sky data sources and licenses](docs/evidence/increment-4/sky-sources/README.md)
