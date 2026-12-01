"""Prepare a randomized, bounded review queue for one exposure month.

This consumes the latest complete `count-mast-month.py` inventory. FITS downloads,
visual filtering, scene construction, Horizons checks and offline render checks are
performed only for randomized candidates actually selected for evaluation.
Prepared candidates remain pending until explicitly approved by `review-mast-month.py`.
"""

from __future__ import annotations

import argparse
import atexit
import hashlib
import importlib.util
import json
import os
import secrets
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from visual_eligibility import FILTER_VERSION


ROOT = Path(__file__).resolve().parents[1]
MONTHLY_INVENTORY_ROOT = ROOT / "docs/evidence/increment-6/inventory/monthly"
MONTHLY_COVERAGE = ROOT / "docs/evidence/increment-4/monthly-exposures/monthly-coverage.json"
LEGACY_BUNDLES = ROOT / "docs/evidence/increment-4/monthly-exposures"
LOCAL_ROOT = ROOT / "downloads/increment-6"
STATE_ROOT = LOCAL_ROOT / "sampling-state"
PREPARED_ROOT = LOCAL_ROOT / "prepared"
EVIDENCE_ROOT = ROOT / "docs/evidence/increment-6/sampling"
COLLECTOR_PATH = ROOT / "scripts/collect-monthly-exposures.py"


def load_collector():
    spec = importlib.util.spec_from_file_location("webb_monthly_collector", COLLECTOR_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load the existing preparation pipeline: {COLLECTOR_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    temp.replace(path)


def append_jsonl(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="") as stream:
        stream.write(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path.is_file():
        return rows
    with path.open("r", encoding="utf-8-sig") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"Invalid JSONL at {path}:{line_number}: {error}") from error
            if isinstance(row, dict):
                rows.append(row)
    return rows


def latest_inventory(month: str, explicit_path: Path | None) -> tuple[Path, dict[str, Any]]:
    if explicit_path is not None:
        summary_path = explicit_path.resolve()
        if summary_path.is_dir():
            summary_path = summary_path / "summary.json"
        if summary_path.name != "summary.json":
            raise ValueError("--inventory must point to a completed inventory directory or its summary.json")
        candidates = [summary_path]
    else:
        month_root = MONTHLY_INVENTORY_ROOT / month
        candidates = sorted(month_root.glob("*/summary.json"), reverse=True) if month_root.is_dir() else []

    for summary_path in candidates:
        if not summary_path.is_file():
            continue
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        if summary.get("complete") is not True or summary.get("month") != month:
            continue
        candidate_path = summary_path.parent / str(summary.get("candidateFile", "cal-products.jsonl"))
        if not candidate_path.is_file():
            continue
        expected_digest = summary.get("candidateFileSha256")
        if expected_digest and sha256_file(candidate_path) != expected_digest:
            raise ValueError(f"Candidate inventory digest mismatch: {candidate_path}")
        return candidate_path, summary
    raise FileNotFoundError(
        f"No complete product inventory found for {month}. Run count-mast-month.py first."
    )


def candidate_identity(product: dict[str, Any]) -> tuple[str, str]:
    uri = str(product.get("dataURI") or "").strip()
    if not uri:
        return "", ""
    version = product.get("prvversion")
    size = product.get("size")
    identity = json.dumps({"dataURI": uri, "prvversion": version, "listedSize": size}, sort_keys=True, separators=(",", ":"))
    key = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return uri, key


def product_candidate(product: dict[str, Any]) -> tuple[str, float, str, str, str, int | None]:
    uri, _key = candidate_identity(product)
    filename = Path(str(product.get("productFilename") or "")).name
    observation_id = str(product.get("observation_id") or product.get("obs_id") or "unknown-observation")
    target = str(product.get("target_name") or "unknown")
    try:
        mjd = float(product.get("exposure_start_mjd"))
    except (TypeError, ValueError):
        mjd = 0.0
    try:
        size = int(product.get("size")) if product.get("size") is not None else None
    except (TypeError, ValueError):
        size = None
    return observation_id, mjd, target, uri, filename, size


def accepted_external(month: str) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}

    def add_complete_bundle(bundle_rel: str, source: str, known_uri: str | None = None, known_id: str | None = None) -> None:
        bundle = (ROOT / bundle_rel).resolve()
        if ROOT not in bundle.parents:
            return
        observation_path = bundle / "observation.json"
        if not observation_path.is_file():
            return
        try:
            observation = json.loads(observation_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        metrics = observation.get("metrics") or {}
        product = observation.get("product") or {}
        uri = str(known_uri or product.get("uri") or "")
        if not uri or metrics.get("accepted") is not True or metrics.get("eligibilityApplied") is not True:
            return
        found[uri] = {"uri": uri, "productId": known_id or product.get("id"), "source": source,
                      "bundle": str(bundle.relative_to(ROOT)).replace("\\", "/")}

    if MONTHLY_COVERAGE.is_file():
        report = json.loads(MONTHLY_COVERAGE.read_text(encoding="utf-8"))
        for item in report.get("exposures", []):
            if item.get("month") == month and item.get("visualDecision", {}).get("accepted") is True:
                product = item.get("product") or {}
                uri = str(item.get("mastDataUri") or product.get("uri") or "")
                bundle_rel = str(item.get("bundle") or "")
                if bundle_rel:
                    add_complete_bundle(bundle_rel, "increment-4 monthly-coverage", uri, product.get("id"))

    month_root = LEGACY_BUNDLES / month
    if month_root.is_dir():
        for observation_path in month_root.rglob("observation.json"):
            try:
                observation = json.loads(observation_path.read_text(encoding="utf-8"))
                add_complete_bundle(str(observation_path.parent.relative_to(ROOT)).replace("\\", "/"), "existing accepted increment-4 bundle")
            except (OSError, json.JSONDecodeError):
                continue
    return found


def load_outcomes(path: Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    rows = read_jsonl(path)
    latest: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = str(row.get("candidateKey") or "")
        if key:
            latest[key] = row
    return rows, latest


def valid_prepared_outcome(row: dict[str, Any]) -> bool:
    if row.get("status") not in {"accepted", "pending-review", "owner-approved"}:
        return False
    bundle_rel = row.get("bundle")
    if not bundle_rel:
        return False
    bundle = (ROOT / str(bundle_rel)).resolve()
    if ROOT not in bundle.parents:
        return False
    observation_path = bundle / "observation.json"
    try:
        observation = json.loads(observation_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    metrics = observation.get("metrics") or {}
    return metrics.get("accepted") is True and metrics.get("eligibilityApplied") is True


def read_state(state_path: Path, month: str, seed_arg: str | None) -> dict[str, Any]:
    if state_path.is_file():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if state.get("month") != month:
            raise ValueError(f"Sampling state month does not match {month}: {state_path}")
        if seed_arg and seed_arg != state.get("seed"):
            raise ValueError("A sampling seed is already persisted for this month; remove neither state nor outcomes. Omit --seed to resume it.")
        return state
    state = {
        "schemaVersion": "monthly-random-sampling-state-1",
        "month": month,
        "seed": seed_arg or secrets.token_hex(16),
        "selectionAlgorithm": "sha256-rank-v1",
        "createdUtc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "candidateIdentity": "sha256(dataURI, prvversion, MAST-listed size)",
    }
    write_json(state_path, state)
    return state


def active_catalog_ids(manifest_path: Path | None, month: str) -> set[str]:
    if manifest_path is None:
        return set()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("schemaVersion") != "published-catalog-1" or not isinstance(manifest.get("entries"), list):
        raise ValueError("--active-manifest must be a complete published-catalog-1 manifest")
    return {
        str(entry.get("id")) for entry in manifest["entries"]
        if isinstance(entry, dict) and entry.get("sourceMonth") == month and entry.get("id")
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", required=True, help="UTC exposure month YYYY-MM")
    parser.add_argument("--total-per-month", type=int, default=10, help="maximum owner-approved cards for this month (default: 10)")
    parser.add_argument("--target", type=int, required=True, help="desired owner-approved count; pending reviews also reserve a place, from 1 to --total-per-month")
    parser.add_argument("--max-candidates-this-run", type=int, default=5, help="bounded candidate evaluations per invocation (default: 5); repeat to resume")
    parser.add_argument("--max-minutes-this-run", type=float, default=30, help="stop starting new candidates after this many minutes (default: 30); current candidate finishes")
    parser.add_argument("--timeout-seconds", type=int, default=90, help="MAST timeout used for downloads (default: 90)")
    parser.add_argument("--seed", help="optional first-run random seed; later runs reuse the saved seed")
    parser.add_argument("--inventory", type=Path, help="specific complete monthly inventory directory or summary.json")
    parser.add_argument("--active-manifest", type=Path, help="current published catalog manifest; IDs already published for this month are skipped")
    parser.add_argument("--retry-failed", action="store_true", help="retry candidates whose latest recorded outcome is failed")
    parser.add_argument("--prepare-one-new", action="store_true",
                        help="prepare at most one additional candidate, regardless of the existing approved monthly sample count")
    args = parser.parse_args()

    month = args.month.strip()
    if len(month) != 7 or month[4] != "-":
        parser.error("--month must be YYYY-MM")
    try:
        year, number = map(int, month.split("-"))
        if number < 1 or number > 12 or year < 1990:
            raise ValueError
    except ValueError:
        parser.error("--month must be a real YYYY-MM month")
    if args.total_per_month < 1 or args.target < 1 or args.target > args.total_per_month:
        parser.error("require 1 <= --target <= --total-per-month")
    if args.max_candidates_this_run < 1 or args.max_minutes_this_run <= 0 or args.timeout_seconds < 1:
        parser.error("candidate cap, runtime limit and timeout must be positive")

    inventory_path, inventory_summary = latest_inventory(month, args.inventory)
    products = read_jsonl(inventory_path)
    products_by_key: dict[str, dict[str, Any]] = {}
    for product in products:
        uri, key = candidate_identity(product)
        filename = Path(str(product.get("productFilename") or "")).name
        if not uri or not filename.lower().endswith("_cal.fits"):
            continue
        products_by_key.setdefault(key, product)

    state_dir = STATE_ROOT / month
    state_dir.mkdir(parents=True, exist_ok=True)
    lock = state_dir / "sampling.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        parser.error(f"A sampler already owns {month}; inspect/remove a stale lock only after confirming no run is active: {lock}")
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(json.dumps({"pid": os.getpid(), "startedUtc": datetime.now(timezone.utc).isoformat(timespec="seconds")}) + "\n")
    atexit.register(lambda: lock.unlink(missing_ok=True))

    state_path = state_dir / "state.json"
    outcomes_path = state_dir / "outcomes.jsonl"
    state = read_state(state_path, month, args.seed)
    state["totalPerMonth"] = args.total_per_month
    state["latestInventory"] = str(inventory_path.relative_to(ROOT)).replace("\\", "/")
    state["latestInventorySha256"] = sha256_file(inventory_path)
    state["latestInventoryRunUtc"] = inventory_summary.get("runUtc")
    state["updatedUtc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    write_json(state_path, state)

    outcome_rows, latest_outcome = load_outcomes(outcomes_path)
    existing = accepted_external(month)
    active_ids = active_catalog_ids(args.active_manifest, month)
    pending_by_key: dict[str, dict[str, Any]] = {}
    for row in latest_outcome.values():
        if not valid_prepared_outcome(row):
            continue
        status = str(row.get("status"))
        uri = str(row.get("dataURI") or "")
        if status == "owner-approved" and uri:
            existing[uri] = {"uri": uri, "productId": row.get("productId"), "source": "increment-6 owner-approved sample", "bundle": row.get("bundle")}
        elif status in {"pending-review", "accepted"}:
            pending_by_key[str(row.get("candidateKey") or "")] = row
    existing_uris = set(existing)
    done_statuses = {"visual-rejected", "technical-omission", "pending-review", "owner-approved", "owner-rejected", "accepted"}
    available: list[tuple[str, str, dict[str, Any]]] = []
    skipped_existing_uri = 0
    skipped_processed = 0
    for key, product in products_by_key.items():
        uri, _ = candidate_identity(product)
        product_id = Path(str(product.get("productFilename") or "")).stem
        if uri in existing_uris or product_id in active_ids:
            skipped_existing_uri += 1
            continue
        latest = latest_outcome.get(key)
        if latest:
            status = str(latest.get("status"))
            abandoned_pending = status == "pending-review" and not valid_prepared_outcome(latest)
            if (status in done_statuses and not abandoned_pending) or (status == "failed" and not args.retry_failed):
                skipped_processed += 1
                continue
        rank = hashlib.sha256(f"{state['seed']}\0{month}\0{key}".encode("utf-8")).hexdigest()
        available.append((rank, key, product))
    available.sort(key=lambda item: item[0])

    accepted_before = len(existing)
    pending_before = len(pending_by_key)
    needed_to_prepare = (max(0, 1 - pending_before) if args.prepare_one_new
                         else max(0, args.target - accepted_before - pending_before))
    processed_this_run = 0
    prepared_this_run = 0
    visual_rejections = 0
    technical_omissions = 0
    failures = 0
    fits_root = LOCAL_ROOT / "fits"
    bundle_root = PREPARED_ROOT
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    evidence_path = EVIDENCE_ROOT / month / f"run-{timestamp}.json"
    run_errors: list[dict[str, str]] = []
    run_started = time.monotonic()
    stop_reason: str | None = None

    if needed_to_prepare and available:
        collector = load_collector()
        for _rank, key, product in available:
            elapsed_minutes = (time.monotonic() - run_started) / 60
            if prepared_this_run >= needed_to_prepare:
                stop_reason = "review-queue-filled"
                break
            if processed_this_run >= args.max_candidates_this_run:
                stop_reason = "candidate-limit"
                break
            if elapsed_minutes >= args.max_minutes_this_run:
                stop_reason = "time-limit-before-next-candidate"
                break
            candidate = product_candidate(product)
            uri = candidate[3]
            product_id = Path(candidate[4]).stem
            attempt_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
            processed_this_run += 1
            print(f"{month}: candidato {processed_this_run}/{args.max_candidates_this_run}: {candidate[4]} ({candidate[5]} bytes MAST)", flush=True)
            try:
                result = collector.process_candidate(month, candidate, bundle_root, fits_root=fits_root, bundle_revision_key=key)
                bundle_rel = str(result["bundle"]).replace("\\", "/")
                append_jsonl(outcomes_path, {"candidateKey": key, "dataURI": uri, "productId": product_id, "status": "pending-review",
                                             "month": month, "filterVersion": FILTER_VERSION, "attemptUtc": attempt_utc,
                                             "bundle": bundle_rel, "renderSha256": result.get("render", {}).get("svg", {}).get("sha256")})
                prepared_this_run += 1
                pending_by_key[key] = {"candidateKey": key, "dataURI": uri, "productId": product_id, "status": "pending-review", "bundle": bundle_rel}
                print(f"  Pasa a revisión humana ({accepted_before + pending_before + prepared_this_run}/{args.target} reservados): {product_id}", flush=True)
            except collector.VisualIneligibleError as error:
                visual_rejections += 1
                append_jsonl(outcomes_path, {"candidateKey": key, "dataURI": uri, "productId": product_id, "status": "visual-rejected",
                                             "month": month, "filterVersion": FILTER_VERSION, "attemptUtc": attempt_utc,
                                             "reason": str(error), "metrics": error.metrics})
                print(f"  Rechazada por filtro visual: {error}", flush=True)
            except Exception as error:
                failures += 1
                message = f"{type(error).__name__}: {error}"
                run_errors.append({"candidateKey": key, "dataURI": uri, "reason": message})
                append_jsonl(outcomes_path, {"candidateKey": key, "dataURI": uri, "productId": product_id, "status": "failed",
                                             "retryable": True, "month": month, "attemptUtc": attempt_utc, "reason": message})
                print(f"  Fallo registrado (reintento explícito con --retry-failed): {message}", flush=True)

    accepted_after = len(existing)
    pending_after = len(pending_by_key)
    if stop_reason is None:
        if accepted_after >= args.target:
            stop_reason = "target-approved"
        elif accepted_after + pending_after >= args.target:
            stop_reason = "awaiting-owner-review"
        elif not available:
            stop_reason = "no-unprocessed-candidates"
        else:
            stop_reason = "run-ended"
    elapsed_minutes = round((time.monotonic() - run_started) / 60, 3)
    report = {
        "schemaVersion": "monthly-random-sampling-run-2",
        "runUtc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "month": month,
        "inventory": {"summary": str((inventory_path.parent / "summary.json").relative_to(ROOT)).replace("\\", "/"),
                      "candidateFile": str(inventory_path.relative_to(ROOT)).replace("\\", "/"),
                      "candidateFileSha256": sha256_file(inventory_path), "candidateProducts": len(products_by_key)},
        "selection": {"algorithm": state["selectionAlgorithm"], "seed": state["seed"], "totalPerMonth": args.total_per_month,
                      "targetOwnerApproved": args.target, "ownerApprovedBefore": accepted_before, "ownerApprovedAfter": accepted_after,
                      "pendingReviewBefore": pending_before, "pendingReviewAfter": pending_after,
                      "targetMet": accepted_after >= args.target, "preparedForReviewThisRun": prepared_this_run,
                      "maxCandidatesThisRun": args.max_candidates_this_run, "processedThisRun": processed_this_run,
                      "maxMinutesThisRun": args.max_minutes_this_run, "elapsedMinutes": elapsed_minutes,
                      "stopReason": stop_reason,
                      "visualRejectionsThisRun": visual_rejections, "failuresThisRun": failures,
                      "skippedExistingApprovedUris": skipped_existing_uri, "skippedPreviouslyProcessedCandidates": skipped_processed,
                      "remainingUnprocessedCandidates": max(0, len(available) - processed_this_run)},
        "criteria": {"candidateProduct": "public JWST NIRCam science-image product ending _cal.fits, unique by dataURI",
                     "technical": ["NRC_IMAGE", "2-D SCI", "compatible DQ when present", "ASDF/GWCS", "Horizons ephemeris", "complete offline bundle and repeated render"],
                      "machineVisualFilterVersion": FILTER_VERSION,
                     "ownerReviewRequired": True},
        "stateFile": str(state_path.relative_to(ROOT)).replace("\\", "/"),
        "outcomesFile": str(outcomes_path.relative_to(ROOT)).replace("\\", "/"),
        "preparedBundlesRoot": str(bundle_root.relative_to(ROOT)).replace("\\", "/"),
        "downloadedFitsRoot": str(fits_root.relative_to(ROOT)).replace("\\", "/"),
        "runErrors": run_errors,
        "limitations": ["Existing increment-6 status=accepted bundles are treated as pending owner review until an owner-approved decision is appended.",
                        "Products already approved for the same dataURI count toward the monthly target, even if MAST later reports a new revision; revision replacement requires an explicit re-evaluation policy.",
                        "Unknown processing failures are recorded as retryable and are skipped on resume unless --retry-failed is passed.",
                        "This script prepares local accepted bundles only; it does not publish them to Cloudflare R2."],
    }
    write_json(evidence_path, report)
    gallery_run = subprocess.run([sys.executable, str(ROOT / "scripts/review-mast-month.py"), "--month", month, "--gallery"],
                                 check=True, capture_output=True, text=True)
    gallery_result = json.loads(gallery_run.stdout)
    print(json.dumps({"month": month, "targetOwnerApproved": args.target, "ownerApproved": accepted_after,
                      "pendingReview": pending_after, "targetMet": accepted_after >= args.target,
                      "preparedForReviewThisRun": prepared_this_run, "processedThisRun": processed_this_run,
                      "visualRejections": visual_rejections, "failures": failures, "stopReason": stop_reason,
                      "reviewGallery": gallery_result["gallery"], "gallerySamples": gallery_result["included"],
                      "evidence": str(evidence_path)}, indent=2))



if __name__ == "__main__":
    main()
