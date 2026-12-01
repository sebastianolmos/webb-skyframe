"""List, approve or reject locally prepared MAST samples for one month."""

from __future__ import annotations

import argparse
import base64
import html
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
STATE_ROOT = ROOT / "downloads/increment-6/sampling-state"
PREPARED_ROOT = ROOT / "downloads/increment-6/prepared"
FITS_ROOT = ROOT / "downloads/increment-6/fits"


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


def append_jsonl(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="") as stream:
        stream.write(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def append_jsonl_batch(path: Path, values: list[dict[str, Any]]) -> None:
    if not values:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = "".join(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n" for value in values)
    with path.open("a", encoding="utf-8", newline="") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())


def latest_rows(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = str(row.get("candidateKey") or "")
        if key:
            latest[key] = row
    return latest


def prepared_bundle(row: dict[str, Any], month: str) -> tuple[Path, dict[str, Any]]:
    relative = str(row.get("bundle") or "")
    if not relative:
        raise ValueError("Outcome has no prepared bundle path")
    bundle = (ROOT / relative).resolve()
    allowed_month_root = (PREPARED_ROOT / month).resolve()
    if not bundle.is_relative_to(allowed_month_root) or bundle == allowed_month_root:
        raise ValueError(f"Bundle is outside the prepared root for {month}: {bundle}")
    observation_path = bundle / "observation.json"
    if not observation_path.is_file():
        raise FileNotFoundError(f"Prepared bundle is missing observation.json: {bundle}")
    observation = json.loads(observation_path.read_text(encoding="utf-8"))
    metrics = observation.get("metrics") or {}
    if metrics.get("accepted") is not True or metrics.get("eligibilityApplied") is not True:
        raise ValueError(f"Bundle is not accepted by visual-filter-1: {bundle}")
    product_id = str(observation.get("product", {}).get("id") or "")
    if product_id != str(row.get("productId") or ""):
        raise ValueError(f"Outcome product ID does not match bundle: {product_id}")
    image_key = Path(str(observation.get("image", {}).get("key") or ""))
    image_path = (bundle / image_key).resolve()
    if not image_path.is_relative_to(bundle) or not image_path.is_file():
        raise ValueError(f"Prepared image is missing or outside its bundle: {image_path}")
    return bundle, observation


def validate_month(parser: argparse.ArgumentParser, raw: str) -> str:
    month = raw.strip()
    if len(month) != 7 or month[4] != "-":
        parser.error("--month must be YYYY-MM")
    try:
        year, number = map(int, month.split("-"))
        if year < 1990 or not 1 <= number <= 12:
            raise ValueError
    except ValueError:
        parser.error("--month must be a real YYYY-MM month")
    return month


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", required=True, help="UTC exposure month YYYY-MM")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--list", action="store_true", help="list samples waiting for owner review")
    mode.add_argument("--gallery", action="store_true", help="write a local HTML gallery of pending card previews")
    mode.add_argument("--product-id", help="product ID to approve or reject")
    mode.add_argument("--approve-all", action="store_true", help="approve every currently pending sample for this month")
    parser.add_argument("--decision", choices=("approve", "reject"), help="owner decision (required with --product-id)")
    parser.add_argument("--reason", help="required explanation for a rejection; optional approval note")
    parser.add_argument("--reviewer", default="local-owner", help="reviewer label recorded in the append-only outcome journal")
    parser.add_argument("--purge-local", action="store_true", help="after rejection, delete that prepared bundle and its retained FITS")
    args = parser.parse_args()
    month = validate_month(parser, args.month)
    if args.product_id and not args.decision:
        parser.error("--decision is required with --product-id")
    if args.approve_all and args.decision not in (None, "approve"):
        parser.error("--approve-all only records approvals")
    if args.approve_all and args.purge_local:
        parser.error("--purge-local cannot be used with --approve-all")
    if args.decision == "reject" and not (args.reason or "").strip():
        parser.error("--reason is required when rejecting a sample")
    if args.purge_local and args.decision != "reject":
        parser.error("--purge-local is only valid with --decision reject")

    state_dir = STATE_ROOT / month
    outcomes_path = state_dir / "outcomes.jsonl"
    rows = read_jsonl(outcomes_path)
    latest = latest_rows(rows)
    reviewable: list[dict[str, Any]] = []
    invalid: list[dict[str, str]] = []
    for candidate_key, row in latest.items():
        if row.get("status") not in {"pending-review", "accepted"}:
            continue
        if row.get("month") != month:
            continue
        try:
            bundle, observation = prepared_bundle(row, month)
        except (OSError, ValueError, json.JSONDecodeError) as error:
            invalid.append({"productId": str(row.get("productId") or "unknown"), "error": str(error)})
            continue
        image_key = str(observation["image"]["key"])
        reviewable.append({
            "candidateKey": candidate_key,
            "productId": row.get("productId"),
            "dataURI": row.get("dataURI"),
            "status": "pending-review" if row.get("status") == "accepted" else row.get("status"),
            "legacyOutcomeStatus": "accepted" if row.get("status") == "accepted" else None,
            "bundle": str(bundle.relative_to(ROOT)).replace("\\", "/"),
            "cardPreview": str((bundle / "real-card.png").relative_to(ROOT)).replace("\\", "/"),
            "scienceImage": str((bundle / image_key).relative_to(ROOT)).replace("\\", "/"),
        })
    reviewable.sort(key=lambda item: (str(item["productId"]), str(item["candidateKey"])))

    if args.list:
        print(json.dumps({"month": month, "pendingReviewCount": len(reviewable), "pendingReview": reviewable, "invalidBundles": invalid}, indent=2))
        return
    if args.gallery:
        cards = []
        for item in reviewable:
            preview = ROOT / str(item["cardPreview"])
            if not preview.is_file():
                invalid.append({"productId": str(item["productId"]), "error": f"Missing card preview: {preview}"})
                continue
            image_data = base64.b64encode(preview.read_bytes()).decode("ascii")
            product_id = html.escape(str(item["productId"]))
            data_uri = html.escape(str(item["dataURI"]))
            approve = html.escape(f'.venv\\Scripts\\python.exe scripts/review-mast-month.py --month {month} --product-id {item["productId"]} --decision approve')
            reject = html.escape(f'.venv\\Scripts\\python.exe scripts/review-mast-month.py --month {month} --product-id {item["productId"]} --decision reject --reason "artefacto visual" --purge-local')
            cards.append(f'''<article><h2>{product_id}</h2><p>{data_uri}</p><img alt="Card preview {product_id}" src="data:image/png;base64,{image_data}"><dl><dt>Aprobar</dt><dd><code>{approve}</code></dd><dt>Rechazar y liberar archivos</dt><dd><code>{reject}</code></dd></dl></article>''')
        gallery = f'''<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="refresh" content="5"><title>Revision MAST {month}</title><style>body{{font:16px system-ui,sans-serif;background:#11151d;color:#eee;margin:24px}}main{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,540px),1fr));gap:24px}}article{{background:#1b2230;padding:16px;border-radius:10px;overflow-wrap:anywhere}}img{{display:block;width:100%;height:auto}}h1,h2{{margin:.3em 0}}p,code{{font-size:12px}}dd{{margin:4px 0 12px}}code{{white-space:normal;color:#b7ddff}}</style></head><body><h1>Muestras pendientes de revision: {html.escape(month)}</h1><p>La pagina se actualiza cada 5 segundos. Las decisiones registradas desaparecen de esta galeria.</p><main>{''.join(cards)}</main></body></html>'''
        gallery_path = state_dir / "review-gallery.html"
        gallery_path.parent.mkdir(parents=True, exist_ok=True)
        temp_gallery_path = gallery_path.with_suffix(".html.tmp")
        temp_gallery_path.write_text(gallery, encoding="utf-8")
        temp_gallery_path.replace(gallery_path)
        print(json.dumps({"month": month, "gallery": str(gallery_path), "included": len(cards), "invalidBundles": invalid}, indent=2))
        return

    lock = state_dir / "sampling.lock"
    state_dir.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        parser.error(f"A sampler or reviewer already owns {month}; inspect/remove a stale lock only after confirming no run is active: {lock}")
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(json.dumps({"pid": os.getpid(), "startedUtc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "operation": "review"}) + "\n")

    try:
        # Reload after acquiring the lock so the decision uses the latest journal state.
        latest = latest_rows(read_jsonl(outcomes_path))
        if args.approve_all:
            pending = [(key, row) for key, row in latest.items()
                       if row.get("month") == month and row.get("status") in {"pending-review", "accepted"}]
            if not pending:
                raise ValueError(f"No pending samples to approve for {month}")
            decisions = []
            reviewed_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
            for candidate_key, row in pending:
                prepared_bundle(row, month)  # Validate every bundle before recording any approvals.
                decisions.append({
                    "schemaVersion": "monthly-owner-review-1", "candidateKey": candidate_key,
                    "dataURI": row.get("dataURI"), "productId": row.get("productId"), "month": month,
                    "status": "owner-approved", "previousStatus": row.get("status"),
                    "reviewedUtc": reviewed_utc, "reviewer": args.reviewer,
                    "reason": (args.reason or "").strip() or "Bulk approval after visual review",
                    "bundle": row.get("bundle"), "localPurgeRequested": False, "localPurgePlannedBytes": 0,
                })
            append_jsonl_batch(outcomes_path, decisions)
            gallery_run = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--month", month, "--gallery"], check=True, capture_output=True, text=True)
            gallery_result = json.loads(gallery_run.stdout)
            print(json.dumps({"month": month, "decision": "owner-approved", "approvedCount": len(decisions),
                              "productIds": [row["productId"] for row in decisions],
                              "gallery": gallery_result["gallery"], "remainingInGallery": gallery_result["included"]}, indent=2))
            return
        matches = [(key, row) for key, row in latest.items() if str(row.get("productId") or "") == args.product_id and row.get("status") in {"pending-review", "accepted"}]
        if len(matches) != 1:
            raise ValueError(f"Expected exactly one pending product {args.product_id!r} for {month}; found {len(matches)}")
        candidate_key, row = matches[0]
        bundle, observation = prepared_bundle(row, month)
        reviewed_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
        decision_status = "owner-approved" if args.decision == "approve" else "owner-rejected"
        product_file = Path(str(observation.get("product", {}).get("file") or "")).name
        fits_path = (FITS_ROOT / month / product_file).resolve() if product_file else None
        fit_month_root = (FITS_ROOT / month).resolve()
        if fits_path is not None and not fits_path.is_relative_to(fit_month_root):
            raise ValueError(f"Unsafe local FITS path from bundle metadata: {fits_path}")
        purge_fits_exists = bool(args.purge_local and fits_path and fits_path.is_file())
        purge_bundle_bytes = sum(path.stat().st_size for path in bundle.rglob("*") if path.is_file()) if args.purge_local else 0
        purge_fits_bytes = fits_path.stat().st_size if purge_fits_exists and fits_path else 0
        decision = {
            "schemaVersion": "monthly-owner-review-1",
            "candidateKey": candidate_key,
            "dataURI": row.get("dataURI"),
            "productId": row.get("productId"),
            "month": month,
            "status": decision_status,
            "previousStatus": row.get("status"),
            "reviewedUtc": reviewed_utc,
            "reviewer": args.reviewer,
            "reason": (args.reason or "").strip() or None,
            "bundle": str(bundle.relative_to(ROOT)).replace("\\", "/"),
            "localPurgeRequested": bool(args.purge_local),
            "localPurgePlannedBytes": purge_bundle_bytes + purge_fits_bytes,
        }
        append_jsonl(outcomes_path, decision)
        purged: list[str] = []
        if args.purge_local:
            shutil.rmtree(bundle)
            purged.append(str(bundle.relative_to(ROOT)).replace("\\", "/"))
            if purge_fits_exists and fits_path:
                fits_path.unlink()
                purged.append(str(fits_path.relative_to(ROOT)).replace("\\", "/"))
        # Regenerate the gallery from the updated journal; an open page refreshes every five seconds.
        gallery_run = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--month", month, "--gallery"], check=True, capture_output=True, text=True)
        gallery_result = json.loads(gallery_run.stdout)
        print(json.dumps({"month": month, "productId": args.product_id, "decision": decision_status,
                          "reason": decision["reason"], "purgedLocalFiles": purged,
                          "purgedBytes": purge_bundle_bytes + purge_fits_bytes,
                          "gallery": gallery_result["gallery"], "remainingInGallery": gallery_result["included"]}, indent=2))
    finally:
        lock.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
