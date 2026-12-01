"""Find the available public JWST/NIRCam science-image observation date range."""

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
DEFAULT_OUTPUT = ROOT / "docs/evidence/increment-6/inventory/date-range"
CRITERIA = {"obs_collection": "JWST", "instrument_name": "NIRCAM*", "dataproduct_type": "image", "intentType": "science", "dataRights": "PUBLIC"}
FIELDS = ("obsid", "obs_id", "obs_collection", "instrument_name", "dataproduct_type", "intentType", "dataRights", "target_name", "t_min", "t_max", "t_obs_release", "proposal_id", "filters")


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


def write_json(path: Path, value: Any) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def digest_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=None, help="new output directory (default: timestamped evidence directory)")
    parser.add_argument("--page-size", type=int, default=5000, help="observation rows per page (default: 5000)")
    parser.add_argument("--timeout-seconds", type=int, default=90, help="MAST request timeout (default: 90)")
    args = parser.parse_args()
    if args.page_size < 1 or args.timeout_seconds < 1:
        parser.error("page size and timeout must be positive")

    now = datetime.now(timezone.utc)
    run_utc = now.isoformat(timespec="seconds")
    output = (args.output or DEFAULT_OUTPUT / now.strftime("%Y%m%dT%H%M%S.%fZ")).resolve()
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

    mast_conf.timeout = args.timeout_seconds
    rows_path = output / "observations.jsonl"
    progress_path = output / "progress.json"
    progress: dict[str, Any] = {
        "schemaVersion": "mast-date-range-progress-1", "runUtc": run_utc, "complete": False,
        "query": {"service": "MAST Observations", "criteria": CRITERIA, "pageSize": args.page_size, "pageNumbering": "1-based"},
        "versions": {"python": sys.version.split()[0], "astroquery": astroquery.__version__, "astropy": astropy.__version__},
        "timeoutSeconds": args.timeout_seconds, "observationCountReportedByMast": None,
        "pagesExpected": None, "pagesCompleted": [], "errors": [],
    }
    write_json(progress_path, progress)
    try:
        print("Consultando cuántas observaciones cumplen los filtros…", flush=True)
        expected = int(Observations.query_criteria_count(**CRITERIA))
        page_count = (expected + args.page_size - 1) // args.page_size
        progress["observationCountReportedByMast"] = expected
        progress["pagesExpected"] = page_count
        write_json(progress_path, progress)

        groups: set[str] = set()
        observation_ids: set[str] = set()
        exposure_dates: list[str] = []
        release_dates: list[str] = []
        exposure_months: Counter[str] = Counter()
        release_months: Counter[str] = Counter()
        missing_exposure = 0
        missing_release = 0
        columns: set[str] = set()

        for page in range(1, page_count + 1):
            print(f"Leyendo observaciones MAST {page}/{page_count}…", flush=True)
            table = Observations.query_criteria(pagesize=args.page_size, page=page, **CRITERIA)
            columns.update(table.colnames)
            new_rows = 0
            with rows_path.open("a", encoding="utf-8", newline="") as stream:
                for row in table:
                    record = {name: plain(row[name]) for name in FIELDS if name in table.colnames}
                    group = str(record.get("obsid") or "")
                    obs_id = str(record.get("obs_id") or group)
                    if group in groups:
                        continue
                    groups.add(group)
                    new_rows += 1
                    obs_id_new = bool(obs_id) and obs_id not in observation_ids
                    if obs_id:
                        observation_ids.add(obs_id)
                    if obs_id_new:
                        exposure_date = date_from_mjd(record.get("t_min"))
                        release_value = record.get("t_obs_release")
                        release_date = date_from_mjd(release_value)
                        release_month = release_date[:7] if release_date else None
                        if exposure_date:
                            exposure_dates.append(exposure_date)
                            exposure_months[exposure_date[:7]] += 1
                        else:
                            missing_exposure += 1
                        if release_month:
                            release_dates.append(release_date)
                            release_months[release_month] += 1
                        else:
                            missing_release += 1
                    stream.write(json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n")
            progress["pagesCompleted"].append({"page": page, "rowsReturned": len(table), "newUniqueGroups": new_rows})
            progress["uniqueObservationGroups"] = len(groups)
            progress["uniqueObservationIds"] = len(observation_ids)
            write_json(progress_path, progress)

        progress.update({
            "complete": True,
            "uniqueObservationGroups": len(groups),
            "uniqueObservationIds": len(observation_ids),
            "rowsMatchMastCount": len(groups) == expected,
            "missingExposureStartRows": missing_exposure,
            "missingObservationReleaseDateRows": missing_release,
            "dateRange": {
                "exposureStart": {"field": "t_min (UTC MJD)", "earliest": min(exposure_dates) if exposure_dates else None, "latest": max(exposure_dates) if exposure_dates else None},
                "observationReleaseDate": {"field": "t_obs_release (UTC MJD)", "earliest": min(release_dates) if release_dates else None, "latest": max(release_dates) if release_dates else None},
            },
            "observationCountsByMonth": {"exposureStart_t_min_UTC": dict(sorted(exposure_months.items())), "observationReleaseDate": dict(sorted(release_months.items()))},
            "availableColumns": sorted(columns),
            "observationsFile": rows_path.name,
            "observationsFileSha256": digest_file(rows_path),
            "limitations": ["This stage counts observation records only; it does not enumerate product files or count unique _cal.fits dataURIs.", "t_obs_release is the MAST observation release-date field, not a verified first-public-download timestamp for each calibrated file."],
        })
        if not progress["rowsMatchMastCount"]:
            progress["complete"] = False
            progress["errors"].append({"stage": "reconciliation", "error": "Unique observation group rows do not match MAST count."})
    except BaseException as error:
        progress["errors"].append({"stage": "date-range-inventory", "error": f"{type(error).__name__}: {error}"})
        progress["failure"] = f"{type(error).__name__}: {error}"
        write_json(progress_path, progress)
        raise

    write_json(progress_path, progress)
    if progress["complete"]:
        write_json(output / "summary.json", progress)
    print(json.dumps({"complete": progress["complete"], "output": str(output), "mastObservationCount": expected,
                      "uniqueObservationGroups": len(groups), "uniqueObservationIds": len(observation_ids),
                      "exposureStartRange": progress.get("dateRange", {}).get("exposureStart")}, indent=2))


if __name__ == "__main__":
    main()
