"""Count unique public JWST/NIRCam science-image _cal.fits products for one exposure month."""

from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import astropy
from astropy.time import Time
import astroquery
from astroquery.mast import Observations, conf as mast_conf


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "docs/evidence/increment-6/inventory/monthly"
CRITERIA = {"obs_collection": "JWST", "instrument_name": "NIRCAM*", "dataproduct_type": "image", "intentType": "science", "dataRights": "PUBLIC"}
PRODUCT_FIELDS = ("obsID", "obs_id", "parent_obsid", "dataURI", "productFilename", "size", "productType", "productGroupDescription", "productSubGroupDescription", "calib_level", "filters", "prvversion")
OBS_FIELDS = ("obsid", "obs_id", "target_name", "instrument_name", "t_min", "t_max", "t_obs_release", "proposal_id", "filters")


def plain(value: Any) -> Any:
    if value is None or getattr(value, "mask", False) is True:
        return None
    if hasattr(value, "item"):
        try:
            value = value.item()
        except (ValueError, AttributeError):
            pass
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
        return None
    return value if isinstance(value, (str, int, float, bool)) else str(value)


def row_value(row: Any, name: str) -> Any:
    return plain(row[name]) if name in row.colnames else None


def write_json(path: Path, value: Any) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def month_bounds(month: str) -> tuple[float, float]:
    year, number = map(int, month.split("-"))
    following = f"{year + 1:04d}-01-01" if number == 12 else f"{year:04d}-{number + 1:02d}-01"
    return Time(f"{month}-01", scale="utc").mjd, Time(following, scale="utc").mjd


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", required=True, help="UTC exposure month in YYYY-MM format")
    parser.add_argument("--output", type=Path, default=None, help="new output directory (default: timestamped month directory)")
    parser.add_argument("--page-size", type=int, default=250, help="observation rows per MAST page (default: 250)")
    parser.add_argument("--product-batch-size", type=int, default=100, help="observations per associated-product request (default: 100)")
    parser.add_argument("--timeout-seconds", type=int, default=90, help="MAST request timeout (default: 90)")
    args = parser.parse_args()
    try:
        bounds = month_bounds(args.month)
    except (ValueError, IndexError):
        parser.error("--month must be a valid YYYY-MM month")
    if len(args.month) != 7 or args.month[4] != "-" or args.page_size < 1 or args.product_batch_size < 1 or args.timeout_seconds < 1:
        parser.error("provide a valid YYYY-MM month and positive page, batch and timeout values")

    now = datetime.now(timezone.utc)
    run_utc = now.isoformat(timespec="seconds")
    output = (args.output or DEFAULT_OUTPUT / args.month / now.strftime("%Y%m%dT%H%M%S.%fZ")).resolve()
    if output == ROOT or ROOT not in output.parents:
        parser.error(f"output must remain inside the repository: {output}")
    output.mkdir(parents=True, exist_ok=True)
    if list(output.iterdir()):
        parser.error(f"refusing to reuse non-empty output directory: {output}")
    lock = output / "inventory.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        parser.error(f"another run owns this output directory: {output}")
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(json.dumps({"pid": os.getpid(), "startedUtc": run_utc}) + "\n")
    atexit.register(lambda: lock.unlink(missing_ok=True))

    criteria = dict(CRITERIA)
    criteria["t_min"] = list(bounds)
    mast_conf.timeout = args.timeout_seconds
    progress_path = output / "progress.json"
    observations_path = output / "observations.jsonl"
    candidates_path = output / "cal-products.jsonl"
    # Preserve the empty-month case as a valid, hashable inventory. MAST can
    # report zero pages for a month with no observations, so the pagination
    # loop below would otherwise never create these files.
    observations_path.touch()
    candidates_path.touch()
    progress: dict[str, Any] = {
        "schemaVersion": "mast-month-product-count-progress-1", "runUtc": run_utc, "complete": False, "month": args.month,
        "query": {"service": "MAST Observations", "criteria": criteria, "dateBasis": "observation exposure start t_min in UTC MJD; response rows are locally assigned to the half-open interval [month start, next-month start)",
                  "productPredicate": "case-insensitive productFilename suffix _cal.fits", "pageSize": args.page_size,
                  "productBatchSize": args.product_batch_size, "pageNumbering": "1-based"},
        "versions": {"python": sys.version.split()[0], "astroquery": astroquery.__version__, "astropy": astropy.__version__},
        "timeoutSeconds": args.timeout_seconds, "observationCountReportedByMast": None, "pagesExpected": None,
        "pagesCompleted": [], "productBatchesCompleted": [], "errors": [],
        "calProductRowsSeen": 0, "uniqueDataUris": 0, "duplicateDataUriRows": 0, "missingDataUriRows": 0,
    }
    write_json(progress_path, progress)

    try:
        print(f"Consultando observaciones con exposición iniciada en {args.month} UTC…", flush=True)
        total_observations = int(Observations.query_criteria_count(**criteria))
        page_count = (total_observations + args.page_size - 1) // args.page_size
        progress["observationCountReportedByMast"] = total_observations
        progress["pagesExpected"] = page_count
        write_json(progress_path, progress)

        seen_groups: set[str] = set()
        seen_obs_ids: set[str] = set()
        seen_uris: set[str] = set()
        all_observation_rows = 0
        in_month_observation_rows = 0
        cal_rows = 0
        duplicate_rows = 0
        missing_uri_rows = 0
        known_product_columns: set[str] = set()
        known_observation_columns: set[str] = set()
        total_known_bytes = 0
        unknown_size_products = 0
        sizes_by_type: Counter[str] = Counter()

        for page in range(1, page_count + 1):
            print(f"{args.month}: observaciones MAST {page}/{page_count}…", flush=True)
            table = Observations.query_criteria(pagesize=args.page_size, page=page, **criteria)
            known_observation_columns.update(table.colnames)
            all_observation_rows += len(table)
            month_table = table[(table["t_min"] >= bounds[0]) & (table["t_min"] < bounds[1])]
            in_month_observation_rows += len(month_table)
            obs_records: list[dict[str, Any]] = []
            group_records: dict[str, dict[str, Any]] = {}
            for row in month_table:
                observation = {name: row_value(row, name) for name in OBS_FIELDS if name in month_table.colnames}
                group = str(observation.get("obsid") or "")
                if not group or group in seen_groups:
                    continue
                seen_groups.add(group)
                obs_id = str(observation.get("obs_id") or group)
                seen_obs_ids.add(obs_id)
                group_records[group] = observation
                obs_records.append(observation)
            with observations_path.open("a", encoding="utf-8", newline="") as stream:
                for observation in obs_records:
                    stream.write(json.dumps(observation, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n")
            progress["pagesCompleted"].append({"page": page, "rowsReturnedByMAST": len(table), "rowsInHalfOpenMonth": len(month_table), "newUniqueObservationGroups": len(obs_records)})
            progress["uniqueObservationGroups"] = len(seen_groups)
            progress["uniqueObservationIds"] = len(seen_obs_ids)
            write_json(progress_path, progress)

            page_product_rows = 0
            for offset in range(0, len(month_table), args.product_batch_size):
                batch = month_table[offset:offset + args.product_batch_size]
                if not len(batch):
                    continue
                products = Observations.get_product_list(batch)
                if products is None:
                    continue
                known_product_columns.update(products.colnames)
                with candidates_path.open("a", encoding="utf-8", newline="") as stream:
                    for product in products:
                        filename = row_value(product, "productFilename")
                        if not isinstance(filename, str) or not filename.lower().endswith("_cal.fits"):
                            continue
                        page_product_rows += 1
                        cal_rows += 1
                        uri_value = row_value(product, "dataURI")
                        if not uri_value:
                            missing_uri_rows += 1
                            continue
                        uri = str(uri_value)
                        if uri in seen_uris:
                            duplicate_rows += 1
                            continue
                        seen_uris.add(uri)
                        parent = str(row_value(product, "parent_obsid") or row_value(product, "obsID") or "")
                        observation = group_records.get(parent, {})
                        candidate = {name: row_value(product, name) for name in PRODUCT_FIELDS if name in products.colnames}
                        candidate.update({"parent_obsid": parent or None, "observation_id": observation.get("obs_id"),
                                          "target_name": observation.get("target_name"), "exposure_start_mjd": observation.get("t_min"),
                                          "observation_release_mjd": observation.get("t_obs_release"), "exposure_month_utc": args.month})
                        size = candidate.get("size")
                        try:
                            total_known_bytes += int(size)
                        except (TypeError, ValueError):
                            unknown_size_products += 1
                        sizes_by_type[str(candidate.get("productType") or "unknown")] += 1
                        stream.write(json.dumps(candidate, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n")
                progress["calProductRowsSeen"] = cal_rows
                progress["uniqueDataUris"] = len(seen_uris)
                progress["duplicateDataUriRows"] = duplicate_rows
                progress["missingDataUriRows"] = missing_uri_rows
                progress["productBatchesCompleted"].append({"observationPage": page, "batchStartOffset": offset,
                                                               "observationRows": len(batch), "calProductRows": page_product_rows,
                                                               "uniqueDataUrisThroughBatch": len(seen_uris)})
                write_json(progress_path, progress)
            if not len(table):
                progress["errors"].append({"stage": "observation-pagination", "page": page, "error": "Empty page before reported observation count was reconciled."})
                break

        progress.update({
            "complete": True,
            "observationRowsReturned": all_observation_rows,
            "observationRowsInMonthHalfOpen": in_month_observation_rows,
            "uniqueObservationGroups": len(seen_groups),
            "uniqueObservationIds": len(seen_obs_ids),
            "queryRowsMatchMastCount": all_observation_rows == total_observations,
            "monthObservationCount": len(seen_groups),
            "calProductRowsSeen": cal_rows,
            "uniqueCalDataProducts": len(seen_uris),
            "duplicateDataUriRows": duplicate_rows,
            "missingDataUriRows": missing_uri_rows,
            "uniqueProductListedBytes": total_known_bytes,
            "productsWithUnknownSize": unknown_size_products,
            "uniqueProductsByProductType": dict(sorted(sizes_by_type.items())),
            "availableColumns": {"observations": sorted(known_observation_columns), "products": sorted(known_product_columns)},
            "observationsFile": observations_path.name,
            "observationsFileSha256": sha256_file(observations_path),
            "candidateFile": candidates_path.name,
            "candidateFileSha256": sha256_file(candidates_path),
            "limitations": ["Counts are grouped by observation exposure-start month (`t_min`), not by archive publication/release date.",
                            "Product bytes are MAST-listed sizes, not downloaded FITS sizes; no FITS data are downloaded.",
                            "This counts unique calibrated product URIs before FITS validation, visual eligibility and scene completeness checks."],
        })
        if not progress["queryRowsMatchMastCount"] or progress["errors"]:
            progress["complete"] = False
            progress["errors"].append({"stage": "reconciliation", "error": "Monthly observation pagination did not reconcile cleanly."})
    except BaseException as error:
        progress["errors"].append({"stage": "monthly-product-inventory", "error": f"{type(error).__name__}: {error}"})
        progress["failure"] = f"{type(error).__name__}: {error}"
        write_json(progress_path, progress)
        raise

    write_json(progress_path, progress)
    if progress["complete"]:
        write_json(output / "summary.json", progress)
    print(json.dumps({"complete": progress["complete"], "month": args.month, "output": str(output),
                      "observations": total_observations, "uniqueCalDataProducts": len(seen_uris),
                      "monthObservations": len(seen_groups), "listedBytes": total_known_bytes, "duplicateRows": duplicate_rows}, indent=2))


if __name__ == "__main__":
    main()
