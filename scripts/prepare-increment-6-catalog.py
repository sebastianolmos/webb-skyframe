"""Build a local, publication-ready generation from owner-approved increment-6 samples.

Only photo-1024.png and the observation/sky/orbit JSON files are staged per new
sample. The six live increment-5 demo entries are carried forward by reference
so preparing this generation cannot remove them from the catalog.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from catalog_retention import MAX_ACTIVE_CARDS, admission_metadata, retire_to_limit


ROOT = Path(__file__).resolve().parents[1]
STATE_ROOT = ROOT / "downloads/increment-6/sampling-state"
PREPARED_ROOT = ROOT / "downloads/increment-6/prepared"
DEFAULT_BASE_CATALOG = ROOT / "docs/evidence/increment-5/catalog"
DEFAULT_OUTPUT_ROOT = ROOT / "downloads/increment-6"
RESOURCE_LIMIT = 8_000_000
MANIFEST_LIMIT = 4_000_000
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,99}$")
HASH_PATTERN = re.compile(r"^[a-f0-9]{64}$")
GENERATION_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,99}$")


def digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object: {path}")
    return value


def load_render_version() -> str:
    version = read_json(ROOT / "scripts/render-versions.json").get("realCard")
    if not isinstance(version, str) or not re.fullmatch(r"real-card-\d+", version):
        raise ValueError("scripts/render-versions.json must define a valid realCard renderer version")
    return version


RENDER_VERSION = load_render_version()


def validate_render_receipt(bundle: Path, product_id: str) -> None:
    receipt = read_json(bundle / "render-receipt.json")
    if receipt.get("result") != "PASS":
        raise ValueError(f"{product_id}: card preview render did not report PASS")
    if receipt.get("renderVersion") != RENDER_VERSION:
        raise ValueError(
            f"{product_id}: card preview uses renderer {receipt.get('renderVersion')!r}; "
            f"expected {RENDER_VERSION!r}"
        )
    for extension in ("svg", "png"):
        path = bundle / f"real-card.{extension}"
        metadata = receipt.get(extension)
        if (not path.is_file() or not isinstance(metadata, dict) or
            metadata.get("bytes") != path.stat().st_size or
            metadata.get("sha256") != digest(path.read_bytes())):
            raise ValueError(f"{product_id}: rendered card {extension.upper()} does not match its receipt")


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8"))


def latest_outcomes(month_root: Path) -> dict[str, dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for journal in sorted(month_root.glob("*/outcomes.jsonl")):
        for line_number, line in enumerate(journal.read_text(encoding="utf-8-sig").splitlines(), 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"Invalid outcome journal {journal}:{line_number}: {error}") from error
            if not isinstance(row, dict) or not row.get("candidateKey"):
                continue
            latest[str(row["candidateKey"])] = row
    return latest


def tuple_of(value: Any, length: int) -> bool:
    return isinstance(value, list) and len(value) == length and all(
        isinstance(number, (int, float)) and not isinstance(number, bool) and number == number and abs(number) != float("inf")
        for number in value
    )


def tuple_list(value: Any, length: int, minimum: int = 0) -> bool:
    return isinstance(value, list) and len(value) >= minimum and all(tuple_of(item, length) for item in value)


def segment_list(value: Any) -> bool:
    return isinstance(value, list) and all(
        isinstance(segment, list) and len(segment) == 2 and tuple_of(segment[0], 2) and tuple_of(segment[1], 2)
        for segment in value
    )


def alt_text(observation: dict[str, Any], region: str) -> str:
    product = observation["product"]
    date = str(observation["time"]["middle"])[:10]
    return (f"James Webb Space Telescope NIRCam exposure of {product.get('target') or 'unnamed field'} on {date}; "
            f"{product.get('detector') or 'unknown detector'} {product.get('filter') or 'unknown filter'}, "
            f"in {region}, with Webb's position at exposure midpoint.")


def validate_legacy_catalog(base_catalog: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    pointer = read_json(base_catalog / "published.json")
    if pointer.get("schemaVersion") != "published-pointer-1":
        raise ValueError("The existing increment-5 catalog pointer has an unsupported schema.")
    manifest_key = str(pointer.get("manifestKey") or "")
    manifest_sha = str(pointer.get("manifestSha256") or "")
    if not HASH_PATTERN.fullmatch(manifest_sha) or manifest_key != f"catalog/{manifest_sha}.json":
        raise ValueError("The existing increment-5 catalog pointer has an invalid manifest reference.")
    manifest_path = base_catalog / "manifests" / f"{manifest_sha}.json"
    payload = manifest_path.read_bytes()
    if digest(payload) != manifest_sha:
        raise ValueError("The existing increment-5 manifest digest does not match its pointer.")
    manifest = json.loads(payload)
    if manifest.get("schemaVersion") != "published-catalog-1" or manifest.get("generation") != pointer.get("generation"):
        raise ValueError("The existing increment-5 manifest does not match its pointer.")
    entries = manifest.get("entries")
    if not isinstance(entries, list) or not 1 <= len(entries) <= 5000:
        raise ValueError("Expected a non-empty published catalog with at most 5,000 entries.")
    return pointer, manifest


def prepare_approved_bundle(row: dict[str, Any], month: str, generation: str) -> tuple[dict[str, Any], dict[str, bytes]]:
    if row.get("status") != "owner-approved" or row.get("month") != month:
        raise ValueError(f"Non-approved or mismatched outcome encountered for {row.get('productId')}.")
    relative_bundle = Path(str(row.get("bundle") or ""))
    if relative_bundle.is_absolute():
        raise ValueError(f"Bundle path must be repository-relative: {relative_bundle}")
    bundle = (ROOT / relative_bundle).resolve()
    month_root = (PREPARED_ROOT / month).resolve()
    if not bundle.is_relative_to(month_root) or bundle == month_root:
        raise ValueError(f"Approved bundle is outside its month directory: {bundle}")

    observation_path = bundle / "observation.json"
    observation = read_json(observation_path)
    product = observation.get("product") or {}
    product_id = str(product.get("id") or "")
    if product_id != str(row.get("productId") or "") or not ID_PATTERN.fullmatch(product_id):
        raise ValueError(f"Approved outcome and bundle product IDs differ: {product_id!r}")
    validate_render_receipt(bundle, product_id)
    if observation.get("schemaVersion") != "real-exposure-1":
        raise ValueError(f"{product_id}: unsupported observation schema")
    if observation.get("versions", {}).get("filter") != "visual-filter-1":
        raise ValueError(f"{product_id}: unexpected visual filter version")
    if observation.get("metrics", {}).get("accepted") is not True or observation.get("metrics", {}).get("eligibilityApplied") is not True:
        raise ValueError(f"{product_id}: bundle is not explicitly accepted by visual-filter-1")
    if not str(product.get("file") or "").lower().endswith("_cal.fits"):
        raise ValueError(f"{product_id}: source is not a calibrated FITS product")

    source_members = observation.get("members")
    if not isinstance(source_members, dict):
        raise ValueError(f"{product_id}: missing bundle member digests")

    image_metadata = observation.get("image") or {}
    image_filename = str(image_metadata.get("key") or "")
    if image_filename != "photo-1024.png" or image_metadata.get("format") != "image/png":
        raise ValueError(f"{product_id}: the published raster must be the embedded photo-1024.png")
    dimensions = image_metadata.get("size")
    if not tuple_of(dimensions, 2) or any(not isinstance(value, int) or value < 1 or value > 8192 for value in dimensions):
        raise ValueError(f"{product_id}: invalid image dimensions")

    resource_paths = {
        "observation": observation_path,
        "photo": bundle / image_filename,
        "sky": bundle / "sky.json",
        "orbit": bundle / "orbit.json",
    }
    resource_payloads: dict[str, bytes] = {}
    resource_digests: dict[str, dict[str, Any]] = {}
    for kind, source_path in resource_paths.items():
        if kind == "observation":
            catalog_observation = dict(observation)
            catalog_versions = dict(observation.get("versions") or {})
            catalog_versions.pop("render", None)
            catalog_versions.pop("catalog", None)
            catalog_observation["versions"] = catalog_versions
            payload = (json.dumps(catalog_observation, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
        else:
            payload = source_path.read_bytes()
        sha = digest(payload)
        member_name = source_path.name
        recorded = source_members.get(member_name)
        if kind != "observation" and (not isinstance(recorded, dict) or recorded.get("bytes") != len(payload) or recorded.get("sha256") != sha):
            raise ValueError(f"{product_id}: recorded digest mismatch for publishable resource {member_name}")
        if not payload or len(payload) > RESOURCE_LIMIT:
            raise ValueError(f"{product_id}: {kind} resource exceeds the Worker limit")
        resource_payloads[kind] = payload
        resource_digests[kind] = {"bytes": len(payload), "sha256": sha}

    photo = resource_payloads["photo"]
    if len(photo) < 24 or photo[:8] != bytes((137, 80, 78, 71, 13, 10, 26, 10)) or photo[12:16] != b"IHDR":
        raise ValueError(f"{product_id}: photo resource is not a valid PNG header")
    png_dimensions = (int.from_bytes(photo[16:20], "big"), int.from_bytes(photo[20:24], "big"))
    if list(png_dimensions) != dimensions:
        raise ValueError(f"{product_id}: PNG dimensions do not match observation.json")

    sky = json.loads(resource_payloads["sky"])
    orbit = json.loads(resource_payloads["orbit"])
    if sky.get("schemaVersion") != "resolved-sky-1" or not isinstance(sky.get("region"), str) or not sky["region"]:
        raise ValueError(f"{product_id}: resolved sky data is incomplete")
    scene = sky.get("scene") or {}
    detail = scene.get("detail") or {}
    if (not tuple_of(scene.get("center"), 2) or not tuple_list(scene.get("footprint"), 2, 4) or len(scene["footprint"]) != 4 or
        not segment_list(scene.get("figureEdges")) or not tuple_list(scene.get("figureStars"), 2, 1) or
        not tuple_list(scene.get("overviewStars"), 3) or not tuple_of(detail.get("center"), 2) or
        not tuple_of(detail.get("sizeDeg"), 2) or not tuple_list(detail.get("corners"), 2, 4) or len(detail["corners"]) != 4 or
        not tuple_list(detail.get("stars"), 3) or not segment_list(detail.get("segments"))):
        raise ValueError(f"{product_id}: resolved sky scene does not satisfy the Worker input contract")
    if orbit.get("schemaVersion") != "resolved-orbit-2":
        raise ValueError(f"{product_id}: expected instant-only resolved-orbit-2")
    orbit_scene = orbit.get("scene") or {}
    if (orbit_scene.get("kind") != "physical" or
        any(not tuple_of(orbit_scene.get(key), 3) for key in ("sun", "earth", "moon", "l2", "webb", "pointing")) or
        not isinstance(orbit_scene.get("camera"), dict) or not tuple_of(orbit_scene["camera"].get("u"), 3) or
        not tuple_of(orbit_scene["camera"].get("v"), 3) or
        not isinstance(orbit_scene.get("localMagnification"), (int, float)) or
        not tuple_of([orbit_scene.get("localMagnification")], 1)):
        raise ValueError(f"{product_id}: resolved orbit scene does not satisfy the Worker input contract")
    if any(key in orbit_scene for key in ("earthTrack", "moonTrack", "webbTrack", "earthTrackEpochsJdTdb", "tracks")) or "tracks" in orbit:
        raise ValueError(f"{product_id}: instant-only orbit data must not contain temporal tracks")

    card_basis = {
        "observation": resource_digests["observation"]["sha256"],
        "orbit": resource_digests["orbit"]["sha256"],
        "photo": resource_digests["photo"]["sha256"],
        "render": RENDER_VERSION,
        "sky": resource_digests["sky"]["sha256"],
    }
    card_version = digest(json.dumps(card_basis, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    object_keys: dict[str, str] = {}
    files: dict[str, bytes] = {}
    for kind, payload in resource_payloads.items():
        sha = resource_digests[kind]["sha256"]
        filename = resource_paths[kind].name
        key = f"{kind}/{product_id}/{sha}/{filename}"
        object_keys[kind] = key
        files[key] = payload

    time_data = observation.get("time") or {}
    entry_time = time_data.get("middle")
    if not isinstance(entry_time, str) or len(entry_time) < 10:
        raise ValueError(f"{product_id}: missing observation midpoint")
    entry = {
        "id": product_id,
        "cardVersion": card_version,
        "versions": {
            "schema": observation["schemaVersion"],
            "data": observation["versions"]["data"],
            "render": RENDER_VERSION,
            "filter": observation["versions"]["filter"],
            "catalog": generation,
        },
        "objectKeys": object_keys,
        "digests": resource_digests,
        "alt": alt_text(observation, sky["region"]),
        "entryTime": entry_time,
        "sourceMonth": month,
    }
    if not 1 <= len(entry["alt"]) <= 1000:
        raise ValueError(f"{product_id}: alt text is outside the Worker limit")
    return entry, files


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-catalog", type=Path, default=DEFAULT_BASE_CATALOG,
                        help="local published catalog package whose active entries are carried forward")
    parser.add_argument("--output", type=Path, help="ignored local package directory; an existing directory is reused only when its generation and object set match")
    parser.add_argument("--generation", help="lowercase generation ID; defaults to a unique UTC timestamp")
    args = parser.parse_args()

    base_catalog = args.base_catalog.resolve()
    if ROOT not in base_catalog.parents:
        raise ValueError("Base catalog must be inside this repository.")
    old_pointer, old_manifest = validate_legacy_catalog(base_catalog)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dt%H%M%Sz").lower()
    generation = args.generation or f"published-increment-6-{timestamp}"
    if not GENERATION_PATTERN.fullmatch(generation):
        raise ValueError("Generation must match the Worker lowercase generation-ID pattern.")

    output = args.output.resolve() if args.output else DEFAULT_OUTPUT_ROOT / f"catalog-{generation}"
    if output == ROOT or ROOT not in output.parents or not output.is_relative_to(DEFAULT_OUTPUT_ROOT):
        raise ValueError(f"Output must be under ignored downloads/increment-6/: {output}")
    base_pointer_sha = digest((base_catalog / "published.json").read_bytes())

    old_entries = list(old_manifest["entries"])
    retired_ids = {item["id"] for item in old_manifest.get("retired", [])}
    entries_by_id: dict[str, dict[str, Any]] = {}
    for entry in old_entries:
        if not ID_PATTERN.fullmatch(str(entry.get("id") or "")):
            raise ValueError("Existing demo manifest contains an invalid observation ID.")
        entries_by_id[str(entry["id"])] = entry

    latest = latest_outcomes(STATE_ROOT)
    approved_rows = [(key, row) for key, row in latest.items() if row.get("status") == "owner-approved"]
    approved_rows.sort(key=lambda pair: (str(pair[1].get("month")), str(pair[1].get("productId")), pair[0]))
    if not approved_rows:
        raise ValueError("No owner-approved increment-6 samples were found.")

    output_objects: dict[str, bytes] = {}
    source_records = []
    duplicates_same_id = 0
    published_rows_without_local_bundle = []
    for _candidate_key, row in approved_rows:
        product_id = str(row.get("productId") or "")
        if product_id in retired_ids:
            continue
        month = str(row.get("month") or "")
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
            raise ValueError(f"Invalid month in owner-approval journal: {month!r}")
        # Actions restores only the candidate bundle. Older approvals already
        # present in the published base manifest need no local bundle to carry
        # forward. When one is available, retain the existing version check.
        if product_id in entries_by_id:
            bundle = (ROOT / str(row.get("bundle") or "")).resolve()
            if not (bundle / "observation.json").is_file():
                duplicates_same_id += 1
                published_rows_without_local_bundle.append(product_id)
                continue
        entry, files = prepare_approved_bundle(row, month, generation)
        existing = entries_by_id.get(entry["id"])
        if existing:
            if existing.get("cardVersion") != entry["cardVersion"]:
                raise ValueError(f"Observation ID {entry['id']} collides with a different active card version; resolve explicitly before publication.")
            duplicates_same_id += 1
            continue
        entries_by_id[entry["id"]] = entry
        output_objects.update(files)
        source_records.append({"id": entry["id"], "month": month, "candidateKey": _candidate_key,
                               "bundle": row["bundle"], "cardVersion": entry["cardVersion"]})

    entries = old_entries + sorted(
        (entry for entry in entries_by_id.values() if entry["id"] not in {old["id"] for old in old_entries}),
        key=lambda item: (str(item.get("sourceMonth", "")), str(item["id"])),
    )
    if len(entries) != len(entries_by_id):
        raise ValueError("Catalog entry assembly produced duplicate IDs.")
    admission_generations = admission_metadata(old_manifest, entries, generation)
    entries, retired, newly_retired = retire_to_limit(
        entries, old_manifest.get("retired", []), admission_generations, MAX_ACTIVE_CARDS
    )
    active_ids = {entry["id"] for entry in entries}
    source_records = [record for record in source_records if record["id"] in active_ids]
    old_ids = {entry["id"] for entry in old_entries}
    active_new_keys = {
        key for entry in entries if entry["id"] not in old_ids
        for key in entry["objectKeys"].values()
    }
    output_objects = {key: payload for key, payload in output_objects.items() if key in active_new_keys}
    if output.exists():
        previous_receipt_path = output / "preparation-receipt.json"
        if not previous_receipt_path.is_file():
            raise FileExistsError(f"Refusing to reuse an existing unrecognized output directory: {output}")
        previous_receipt = read_json(previous_receipt_path)
        old_staged_keys = {str(item.get("key")) for item in previous_receipt.get("newObjects", [])}
        if (previous_receipt.get("generation") != generation or
            previous_receipt.get("basePointerSha256") != base_pointer_sha or
            previous_receipt.get("activeCardLimit") != MAX_ACTIVE_CARDS or
            previous_receipt.get("entryCount") != len(entries) or
            previous_receipt.get("newlyRetired") != [
                {"id": entry["id"], "cardVersion": entry["cardVersion"]} for entry in newly_retired
            ] or
            old_staged_keys != set(output_objects)):
            raise FileExistsError(f"Existing package does not match this generation's staged object set: {output}")
        actual_staged_keys = {
            path.relative_to(output / "objects").as_posix()
            for path in (output / "objects").rglob("*") if path.is_file()
        } if (output / "objects").is_dir() else set()
        if actual_staged_keys != set(output_objects):
            raise FileExistsError(f"Existing package contains missing or extra staged files: {output}")
    render_versions = {entry["versions"]["render"] for entry in entries}
    if len(render_versions) != 1:
        raise ValueError(f"Catalog generations must share one renderer version; found {sorted(render_versions)}")

    new_manifest: dict[str, Any] = {
        "schemaVersion": "published-catalog-1",
        "generation": generation,
        "renderVersion": next(iter(render_versions)),
        "admissionGenerations": admission_generations,
        "entries": entries,
    }
    if retired:
        new_manifest["retired"] = retired
    manifest_bytes = (json.dumps(new_manifest, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    if len(manifest_bytes) > MANIFEST_LIMIT:
        raise ValueError(f"Generation manifest is {len(manifest_bytes)} bytes, above Worker limit {MANIFEST_LIMIT}.")
    manifest_sha = digest(manifest_bytes)
    manifest_key = f"catalog/{manifest_sha}.json"
    pointer = {"schemaVersion": "published-pointer-1", "generation": generation,
               "manifestKey": manifest_key, "manifestSha256": manifest_sha}
    pointer_bytes = (json.dumps(pointer, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    cleanup_receipt = {
        "schemaVersion": "retirement-cleanup-1",
        "baseGeneration": old_pointer["generation"],
        "basePointerSha256": base_pointer_sha,
        "baseEntryCount": len(old_entries),
        "generation": generation,
        "manifestKey": manifest_key,
        "manifestSha256": manifest_sha,
        "pointerSha256": digest(pointer_bytes),
        "activeCardLimit": MAX_ACTIVE_CARDS,
        "retired": [
            {"id": entry["id"], "cardVersion": entry["cardVersion"],
             "objectKeys": entry["objectKeys"]}
            for entry in newly_retired
        ],
    }
    cleanup_bytes = (json.dumps(cleanup_receipt, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    cleanup_key = f"collector/retirement/{generation}.json"
    if output.exists():
        if (previous_receipt.get("cleanupReceiptSha256") != digest(cleanup_bytes) or
            not (output / "cleanup-receipt.json").is_file() or
            digest((output / "cleanup-receipt.json").read_bytes()) != digest(cleanup_bytes)):
            raise FileExistsError(f"Existing package has a different cleanup receipt: {output}")

    for key, payload in output_objects.items():
        destination = output / "objects" / key
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(payload)
    manifest_path = output / "manifests" / f"{manifest_sha}.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_bytes(manifest_bytes)
    write_json(output / "published.json", pointer)
    (output / "cleanup-receipt.json").write_bytes(cleanup_bytes)
    # Object keys are unique by kind/id/digest, so sum unique keys for active generation accounting.
    active_key_bytes: dict[str, int] = {}
    for entry in entries:
        for kind in ("observation", "photo", "sky", "orbit"):
            active_key_bytes[entry["objectKeys"][kind]] = int(entry["digests"][kind]["bytes"])
    receipt = {
        "result": "PASS",
        "mode": "local package only; no remote R2 writes",
        "generation": generation,
        "baseGeneration": old_pointer["generation"],
        "basePointerSha256": base_pointer_sha,
        "manifestKey": manifest_key,
        "manifestSha256": manifest_sha,
        "manifestBytes": len(manifest_bytes),
        "entryCount": len(entries),
        "newlyRetired": [{"id": entry["id"], "cardVersion": entry["cardVersion"]} for entry in newly_retired],
        "activeCardLimit": MAX_ACTIVE_CARDS,
        "baseEntryCount": len(old_entries),
        "cleanupReceiptKey": cleanup_key,
        "cleanupReceiptSha256": digest(cleanup_bytes),
        "cleanupReceiptBytes": len(cleanup_bytes),
        "carriedForwardDemoEntries": len(old_entries),
        "ownerApprovedSourceCount": len(approved_rows),
        "newEntries": len(source_records),
        "duplicateSameVersionEntriesSkipped": duplicates_same_id,
        "publishedRowsWithoutLocalBundleSkipped": sorted(set(published_rows_without_local_bundle)),
        "newObjectCount": len(output_objects),
        "newObjectBytes": sum(map(len, output_objects.values())),
        "activeReferencedObjectCount": len(active_key_bytes),
        "activeReferencedObjectBytes": sum(active_key_bytes.values()),
        "newObjects": [{"key": key, "bytes": len(payload), "sha256": digest(payload)} for key, payload in sorted(output_objects.items())],
        "entries": source_records,
        "pointerLast": True,
        "sourcePolicy": "latest per-product owner-approved outcome; four publish resources only",
    }
    write_json(output / "preparation-receipt.json", receipt)
    print(json.dumps({"result": "PASS", "generation": generation, "baseGeneration": old_pointer["generation"],
                      "entries": len(entries), "newEntries": len(source_records), "newObjectCount": len(output_objects),
                      "newObjectBytes": sum(map(len, output_objects.values())), "manifestBytes": len(manifest_bytes),
                      "manifestSha256": manifest_sha, "output": str(output)}, indent=2))


if __name__ == "__main__":
    main()
