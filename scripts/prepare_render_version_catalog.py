"""Prepare new catalog card versions without rewriting science dependencies."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from catalog_retention import MAX_ACTIVE_CARDS


ROOT = Path(__file__).resolve().parents[1]
DOWNLOADS_ROOT = ROOT / "downloads/increment-6"
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,99}$")
HASH_PATTERN = re.compile(r"^[a-f0-9]{64}$")
GENERATION_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,99}$")
def digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def write_json(path: Path, value: Any) -> bytes:
    payload = (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return payload


def card_version(entry: dict[str, Any]) -> str:
    basis = {
        "observation": entry["digests"]["observation"]["sha256"],
        "orbit": entry["digests"]["orbit"]["sha256"],
        "photo": entry["digests"]["photo"]["sha256"],
        "render": entry["versions"]["render"],
        "sky": entry["digests"]["sky"]["sha256"],
    }
    return digest(json.dumps(basis, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8"))


def prepare_generation(
    base_directory: Path,
    output: Path,
    generation: str,
    render_version: str,
) -> dict[str, Any]:
    base_directory = base_directory.resolve()
    output = output.resolve()
    if DOWNLOADS_ROOT.resolve() not in base_directory.parents or DOWNLOADS_ROOT.resolve() not in output.parents:
        raise ValueError("Base and output directories must be inside downloads/increment-6/.")
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite an existing package: {output}")
    if not GENERATION_PATTERN.fullmatch(generation):
        raise ValueError("Generation does not match the Worker catalog-generation alphabet.")
    if not isinstance(render_version, str) or not render_version or len(render_version) > 100:
        raise ValueError("Renderer version must contain 1 to 100 characters.")

    pointer_path = base_directory / "published.json"
    pointer_bytes = pointer_path.read_bytes()
    pointer = json.loads(pointer_bytes)
    manifest_key = pointer.get("manifestKey", "")
    manifest_sha = pointer.get("manifestSha256", "")
    if (
        pointer.get("schemaVersion") != "published-pointer-1"
        or not HASH_PATTERN.fullmatch(str(manifest_sha))
        or manifest_key != f"catalog/{manifest_sha}.json"
        or not isinstance(pointer.get("generation"), str)
        or not GENERATION_PATTERN.fullmatch(pointer["generation"])
    ):
        raise ValueError("Base catalog pointer is invalid.")

    manifest_path = base_directory / "manifests" / f"{manifest_sha}.json"
    manifest_bytes = manifest_path.read_bytes()
    if digest(manifest_bytes) != manifest_sha:
        raise ValueError("Base catalog manifest digest does not match its pointer.")
    manifest = json.loads(manifest_bytes)
    base_generation = pointer["generation"]
    old_render_version = manifest.get("renderVersion")
    if (
        manifest.get("schemaVersion") != "published-catalog-1"
        or manifest.get("generation") != base_generation
        or not isinstance(old_render_version, str)
        or not isinstance(manifest.get("entries"), list)
        or not manifest["entries"]
    ):
        raise ValueError("Base catalog manifest is invalid or empty.")
    if old_render_version == render_version:
        raise ValueError("Renderer version must differ from the active catalog version.")

    base_pointer_sha = digest(pointer_bytes)
    reversioned: list[dict[str, str]] = []
    active_ids: set[str] = set()
    for entry in manifest["entries"]:
        product_id = entry.get("id")
        if not isinstance(product_id, str) or not ID_PATTERN.fullmatch(product_id) or product_id in active_ids:
            raise ValueError("Base catalog contains an invalid or duplicate active ID.")
        active_ids.add(product_id)
        if (
            entry.get("versions", {}).get("render") != old_render_version
            or card_version(entry) != entry.get("cardVersion")
        ):
            raise ValueError(f"{product_id}: base card version or renderer version is inconsistent.")
        old_card_version = entry["cardVersion"]
        entry["versions"]["render"] = render_version
        entry["cardVersion"] = card_version(entry)
        if entry["cardVersion"] == old_card_version:
            raise ValueError(f"{product_id}: card URL did not change after the renderer version bump.")
        reversioned.append({
            "id": product_id,
            "priorCardVersion": old_card_version,
            "cardVersion": entry["cardVersion"],
        })

    manifest["generation"] = generation
    manifest["renderVersion"] = render_version
    manifest_bytes = (json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    manifest_limit = 4_000_000
    if len(manifest_bytes) > manifest_limit:
        raise ValueError(f"New manifest is {len(manifest_bytes)} bytes, above Worker limit {manifest_limit}.")
    manifest_sha = digest(manifest_bytes)
    manifest_key = f"catalog/{manifest_sha}.json"
    pointer = {
        "schemaVersion": "published-pointer-1",
        "generation": generation,
        "manifestKey": manifest_key,
        "manifestSha256": manifest_sha,
    }
    pointer_bytes = (json.dumps(pointer, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    cleanup = {
        "schemaVersion": "retirement-cleanup-1",
        "baseGeneration": base_generation,
        "basePointerSha256": base_pointer_sha,
        "baseEntryCount": len(manifest["entries"]),
        "generation": generation,
        "manifestKey": manifest_key,
        "manifestSha256": manifest_sha,
        "pointerSha256": digest(pointer_bytes),
        "activeCardLimit": MAX_ACTIVE_CARDS,
        "retired": [],
    }
    cleanup_bytes = (json.dumps(cleanup, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")

    manifest_path = output / "manifests" / f"{manifest_sha}.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_bytes(manifest_bytes)
    (output / "published.json").write_bytes(pointer_bytes)
    (output / "cleanup-receipt.json").write_bytes(cleanup_bytes)
    receipt = {
        "result": "PASS",
        "mode": "local package only; no remote R2 writes",
        "packageType": "renderer-version-migration-1",
        "generation": generation,
        "baseGeneration": base_generation,
        "basePointerSha256": base_pointer_sha,
        "baseEntryCount": len(manifest["entries"]),
        "manifestKey": manifest_key,
        "manifestSha256": manifest_sha,
        "manifestBytes": len(manifest_bytes),
        "entryCount": len(manifest["entries"]),
        "renderVersion": render_version,
        "reversionedEntryCount": len(reversioned),
        "newEntries": 0,
        "entries": [],
        "newlyRetired": [],
        "newObjectCount": 0,
        "newObjectBytes": 0,
        "newObjects": [],
        "reversioned": reversioned,
        "activeCardLimit": MAX_ACTIVE_CARDS,
        "cleanupReceiptKey": f"collector/retirement/{generation}.json",
        "cleanupReceiptSha256": digest(cleanup_bytes),
        "cleanupReceiptBytes": len(cleanup_bytes),
    }
    write_json(output / "preparation-receipt.json", receipt)
    return {
        "result": "PASS",
        "generation": generation,
        "baseGeneration": base_generation,
        "baseEntries": len(manifest["entries"]),
        "renderVersion": render_version,
        "newObservationObjects": 0,
        "newObservationBytes": 0,
        "manifestBytes": len(manifest_bytes),
        "manifestSha256": manifest_sha,
        "output": str(output),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-directory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--generation", required=True)
    parser.add_argument("--render-version", required=True)
    args = parser.parse_args()
    result = prepare_generation(args.base_directory, args.output, args.generation, args.render_version)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
