"""EXPERIMENTAL all-at-once inventory; superseded by discover-mast-date-range.py and count-mast-month.py.

Do not use this prototype for the increment-6 inventory. It combines observation
pagination with product enumeration in every page and can stall on large batches.
"""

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
DEFAULT_OUTPUT = ROOT / "docs/evidence/increment-6/inventory"
CRITERIA = {
    "obs_collection": "JWST",
    "instrument_name": "NIRCAM*",
    "dataproduct_type": "image",
    "intentType": "science",
    "dataRights": "PUBLIC",
}
PRODUCT_COLUMNS = (
    "obsID", "obs_id", "parent_obsid", "dataURI", "productFilename", "size",
    "productType", "productGroupDescription", "productSubGroupDescription",
    "calib_level", "filters", "prvversion", "obs_release_date",
)
OBSERVATION_COLUMNS = (
    "obsid", "obs_id", "obs_collection", "instrument_name", "dataproduct_type",
    "intentType", "dataRights", "target_name", "t_min", "t_max",
    "obs_release_date", "proposal_id", "filters",
)


def plain(value: Any) -> Any:
    """Convert Astropy/NumPy/masked values to strict JSON-compatible values."""
    if value is None:
        return None
    if getattr(value, "mask", False) is True:
        return None
    if hasattr(value, "item"):
        try:
            value = value.item()
        except (ValueError, AttributeError):
            pass
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, (str, int, float, bool)):
        if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
            return None
        return value
    return str(value)


def row_value(row: Any, name: str) -> Any:
    return plain(row[name]) if name in row.colnames else None


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def digest_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def month_from_mjd(value: Any) -> str | None:
    try:
        return Time(float(value), format="mjd", scale="utc").to_datetime().strftime("%Y-%m")
    except (TypeError, ValueError, OverflowError):
        return None


def date_from_mjd(value: Any) -> str | None:
    try:
        return Time(float(value), format="mjd", scale="utc").to_value("iso", subfmt="date")
    except (TypeError, ValueError, OverflowError):
        return None


def month_from_date(value: Any) -> str | None:
    if value in (None, "", "--", "N/A"):
        return None
    text = str(value).strip()
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).strftime("%Y-%m")
    except ValueError:
        return text[:7] if len(text) >= 7 and text[4:5] == "-" else None


def append_jsonl(path: Path, record: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8", newline="") as stream:
        stream.write(json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=None, help="output directory (default: timestamped child of docs/evidence/increment-6/inventory)")
    parser.add_argument("--page-size", type=int, default=500, help="observation rows per MAST page (default: 500)")
    parser.add_argument("--timeout-seconds", type=int, default=90, help="MAST request timeout (default: 90)")
    args = parser.parse_args()
    if args.page_size < 1 or args.timeout_seconds < 1:
        parser.error("page size and timeout must be positive")

    run_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    output = (args.output or DEFAULT_OUTPUT / run_id).resolve()
    if output == ROOT or ROOT not in output.parents:
        parser.error(f"output must be a child of the repository: {output}")
    output.mkdir(parents=True, exist_ok=True)
    existing = list(output.iterdir())
    if existing:
        parser.error(f"refusing to reuse non-empty inventory run directory: {output}")
    lock_path = output / "inventory.lock"
    try:
        lock_fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        parser.error(f"another inventory run owns this output directory: {output}")
    with os.fdopen(lock_fd, "w", encoding="utf-8") as lock_stream:
        lock_stream.write(json.dumps({"pid": os.getpid(), "startedUtc": run_utc}) + "\n")
    atexit.register(lambda: lock_path.unlink(missing_ok=True))
    candidates_path = output / "candidates.jsonl"
    observations_path = output / "observations.jsonl"
    progress_path = output / "progress.json"
    for path in (candidates_path, observations_path):
        if path.exists() and path.stat().st_size:
            parser.error(f"refusing to overwrite non-empty inventory output: {path}")

    mast_conf.timeout = args.timeout_seconds
    criteria = dict(CRITERIA)
    progress: dict[str, Any] = {
        "schemaVersion": "mast-candidate-inventory-progress-1",
        "runUtc": run_utc,
        "complete": False,
        "query": {"service": "MAST Observations.query_criteria", "criteria": criteria,
                  "productPredicate": "case-insensitive productFilename suffix _cal.fits",
                  "pageSize": args.page_size, "pageNumbering": "Astroquery MAST pages are 1-based"},
        "versions": {"python": sys.version.split()[0], "astroquery": astroquery.__version__, "astropy": astropy.__version__},
        "timeoutSeconds": args.timeout_seconds,
        "observationCountReportedByMast": None,
        "observationPagesExpected": None,
        "observationPagesCompleted": [],
        "productBatchesCompleted": [],
        "errors": [],
        "uniqueObservationRows": 0,
        "calProductRowsSeen": 0,
        "uniqueCalDataUris": 0,
        "duplicateCalDataUriRows": 0,
        "missingDataUriRows": 0,
    }
    write_json(progress_path, progress)

    try:
        print("Consultando total de observaciones con los criterios documentados…", flush=True)
        reported_total = int(Observations.query_criteria_count(**criteria))
        expected_pages = (reported_total + args.page_size - 1) // args.page_size
        progress["observationCountReportedByMast"] = reported_total
        progress["observationPagesExpected"] = expected_pages
        write_json(progress_path, progress)

        seen_obs_group_ids: set[str] = set()
        seen_observation_ids: set[str] = set()
        seen_uris: set[str] = set()
        uri_counts: Counter[str] = Counter()
        by_release_month: Counter[str] = Counter()
        by_exposure_month: Counter[str] = Counter()
        product_by_release_month: Counter[str] = Counter()
        product_by_exposure_month: Counter[str] = Counter()
        observation_by_group: dict[str, dict[str, Any]] = {}
        release_dates: list[str] = []
        exposure_dates: list[str] = []
        missing_release_date = 0
        missing_exposure_date = 0
        unique_products = 0
        product_rows_seen = 0
        duplicate_uri_rows = 0
        missing_uri_rows = 0
        known_product_columns: set[str] = set()
        known_observation_columns: set[str] = set()

        for page in range(1, expected_pages + 1):
            print(f"MAST observaciones página {page}/{expected_pages}…", flush=True)
            observations = Observations.query_criteria(pagesize=args.page_size, page=page, **criteria)
            known_observation_columns.update(observations.colnames)
            page_records: list[dict[str, Any]] = []
            for row in observations:
                observation = {name: row_value(row, name) for name in OBSERVATION_COLUMNS if name in observations.colnames}
                obs_group_id = str(observation.get("obsid") or "")
                obs_id = str(observation.get("obs_id") or obs_group_id)
                if obs_group_id:
                    observation_by_group[obs_group_id] = observation
                if obs_group_id and obs_group_id not in seen_obs_group_ids:
                    seen_obs_group_ids.add(obs_group_id)
                    is_new_observation = bool(obs_id) and obs_id not in seen_observation_ids
                    if is_new_observation:
                        seen_observation_ids.add(obs_id)
                    if is_new_observation:
                        release_value = observation.get("obs_release_date")
                        exposure_value = observation.get("t_min")
                        release_month = month_from_date(release_value)
                        exposure_month = month_from_mjd(exposure_value)
                        release_day = str(release_value)[:10] if release_month else None
                        exposure_day = date_from_mjd(exposure_value)
                        if release_month:
                            by_release_month[release_month] += 1
                            release_dates.append(release_day)
                        else:
                            missing_release_date += 1
                        if exposure_month:
                            by_exposure_month[exposure_month] += 1
                            if exposure_day:
                                exposure_dates.append(exposure_day)
                        else:
                            missing_exposure_date += 1
                    page_records.append(observation)
                    append_jsonl(observations_path, observation)
            progress["observationPagesCompleted"].append({"page": page, "rowsReturned": len(observations), "newUniqueObservationRows": len(page_records)})
            progress["uniqueObservationRows"] = len(seen_obs_group_ids)
            progress["uniqueObservationIds"] = len(seen_observation_ids)
            write_json(progress_path, progress)

            # Product queries are batched by observation result page. This is read-only;
            # products are de-duplicated by their canonical MAST dataURI.
            if len(observations):
                try:
                    products = Observations.get_product_list(observations)
                except Exception as error:
                    progress["errors"].append({"stage": "get_product_list", "observationPage": page, "error": f"{type(error).__name__}: {error}"})
                    write_json(progress_path, progress)
                    raise
                known_product_columns.update(products.colnames)
                page_product_rows = 0
                for product in products:
                    filename = row_value(product, "productFilename")
                    if not isinstance(filename, str) or not filename.lower().endswith("_cal.fits"):
                        continue
                    page_product_rows += 1
                    product_rows_seen += 1
                    uri = row_value(product, "dataURI")
                    if not uri:
                        missing_uri_rows += 1
                        continue
                    uri = str(uri)
                    uri_counts[uri] += 1
                    if uri in seen_uris:
                        duplicate_uri_rows += 1
                        continue
                    seen_uris.add(uri)
                    unique_products += 1
                    parent = str(row_value(product, "parent_obsid") or row_value(product, "obsID") or "")
                    release_date = row_value(product, "obs_release_date")
                    parent_observation = observation_by_group.get(parent, {})
                    product_release_month = month_from_date(release_date)
                    observation_release_month = month_from_date(parent_observation.get("obs_release_date"))
                    release_month = product_release_month or observation_release_month
                    exposure_month = month_from_mjd(parent_observation.get("t_min"))
                    candidate = {name: row_value(product, name) for name in PRODUCT_COLUMNS if name in products.colnames}
                    candidate.update({"parent_obsid": parent or None, "obs_release_date": release_date,
                                     "observation_id": parent_observation.get("obs_id"),
                                     "target_name": parent_observation.get("target_name"),
                                     "instrument_name": parent_observation.get("instrument_name"),
                                     "observation_release_date": parent_observation.get("obs_release_date"),
                                     "release_month": release_month,
                                     "release_month_source": "product" if product_release_month else ("observation" if observation_release_month else None),
                                     "exposure_start_mjd": plain(parent_observation.get("t_min")),
                                     "exposure_month": exposure_month})
                    if release_month:
                        product_by_release_month[release_month] += 1
                    if exposure_month:
                        product_by_exposure_month[exposure_month] += 1
                    append_jsonl(candidates_path, candidate)
                progress["productBatchesCompleted"].append({"observationPage": page, "calProductRows": page_product_rows, "uniqueCalDataUrisThroughPage": unique_products})
                progress["calProductRowsSeen"] = product_rows_seen
                progress["uniqueCalDataUris"] = unique_products
                progress["duplicateCalDataUriRows"] = duplicate_uri_rows
                progress["missingDataUriRows"] = missing_uri_rows
                write_json(progress_path, progress)

        progress.update({
            "complete": True,
            "observationPagesReturned": len(progress["observationPagesCompleted"]),
            "observationRowsMatchReportedCount": len(seen_obs_group_ids) == reported_total,
            "candidateFile": candidates_path.name,
            "candidateFileSha256": digest_file(candidates_path),
            "observationFile": observations_path.name,
            "observationFileSha256": digest_file(observations_path),
            "uniqueObservationRows": len(seen_obs_group_ids),
            "uniqueObservationIds": len(seen_observation_ids),
            "calProductRowsSeen": product_rows_seen,
            "uniqueCalDataUris": unique_products,
            "duplicateCalDataUriRows": duplicate_uri_rows,
            "missingDataUriRows": missing_uri_rows,
            "missingObservationReleaseDateRows": missing_release_date,
            "missingObservationExposureDateRows": missing_exposure_date,
            "availableColumns": {"observations": sorted(known_observation_columns), "products": sorted(known_product_columns)},
            "countsByMonth": {
                "observationsByReleaseDate_month": dict(sorted(by_release_month.items())),
                "observationsByExposureStart_t_min_month": dict(sorted(by_exposure_month.items())),
                "calProductsByReleaseDate_month": dict(sorted(product_by_release_month.items())),
                "calProductsByExposureStart_t_min_month": dict(sorted(product_by_exposure_month.items())),
            },
            "dateRange": {
                "observationReleaseDate": {"field": "obs_release_date", "earliestDate": min(release_dates) if release_dates else None, "latestDate": max(release_dates) if release_dates else None,
                                            "earliestMonth": min(by_release_month) if by_release_month else None, "latestMonth": max(by_release_month) if by_release_month else None},
                "observationExposureStart": {"field": "t_min (UTC MJD)", "earliestDate": min(exposure_dates) if exposure_dates else None, "latestDate": max(exposure_dates) if exposure_dates else None,
                                             "earliestMonth": min(by_exposure_month) if by_exposure_month else None, "latestMonth": max(by_exposure_month) if by_exposure_month else None},
            },
            "limitations": [
                "obs_release_date is the MAST observation release-date field, not a verified timestamp for when a specific calibrated product first became publicly downloadable.",
                "Product revisions are represented only by MAST fields returned in this query (including prvversion if supplied); this inventory does not download FITS files or compute content digests.",
                "Completeness requires all expected observation pages and product batches to complete, no query errors, and unique observation row count to equal the MAST count response.",
                "Per-month observation counts are grouped by observation release date or t_min exposure-start date; the candidate JSONL separately retains each unique calibrated product URI.",
            ],
        })
    except BaseException as error:
        progress["errors"].append({"stage": "inventory", "error": f"{type(error).__name__}: {error}"})
        progress["failure"] = f"{type(error).__name__}: {error}"
        write_json(progress_path, progress)
        raise

    write_json(progress_path, progress)
    with (output / "summary.json").open("w", encoding="utf-8") as stream:
        json.dump(progress, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"complete": progress["complete"], "output": str(output),
                      "mastObservationCount": progress["observationCountReportedByMast"],
                      "uniqueObservationRows": progress["uniqueObservationRows"],
                      "uniqueObservationIds": progress["uniqueObservationIds"],
                      "uniqueCalDataUris": progress["uniqueCalDataUris"],
                      "duplicateUriRows": progress["duplicateCalDataUriRows"],
                      "observationRowsMatchReportedCount": progress["observationRowsMatchReportedCount"]}, indent=2))


if __name__ == "__main__":
    main()
