"""Record the planned live retirement in the approval artifact before publication."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from catalog_retention import MAX_ACTIVE_CARDS, admission_metadata, admission_sort_key


def load_catalog_package(base: Path) -> tuple[dict, dict]:
    pointer = json.loads((base / "published.json").read_text(encoding="utf-8-sig"))
    manifest_sha = pointer.get("manifestSha256")
    if pointer.get("schemaVersion") != "published-pointer-1" or pointer.get("manifestKey") != f"catalog/{manifest_sha}.json":
        raise ValueError("Base catalog pointer is invalid.")
    manifest_bytes = (base / "manifests" / f"{manifest_sha}.json").read_bytes()
    if hashlib.sha256(manifest_bytes).hexdigest() != manifest_sha:
        raise ValueError("Base catalog manifest digest is invalid.")
    manifest = json.loads(manifest_bytes)
    if manifest.get("schemaVersion") != "published-catalog-1" or manifest.get("generation") != pointer.get("generation") or not isinstance(manifest.get("entries"), list):
        raise ValueError("Base catalog manifest does not match the pointer.")
    return pointer, manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", type=Path, required=True)
    args = parser.parse_args()
    artifact = args.artifact_root.resolve()
    candidate = json.loads((artifact / "candidate.json").read_text(encoding="utf-8-sig"))
    pointer, manifest = load_catalog_package(artifact / "base-catalog")
    entries = [dict(entry) for entry in manifest["entries"]]
    if MAX_ACTIVE_CARDS == 808 and len(entries) != 808:
        raise ValueError(f"Temporary retirement trial requires 808 current cards; found {len(entries)}.")
    candidate_id = candidate["productId"]
    if candidate_id in {entry["id"] for entry in entries} or candidate_id in {item["id"] for item in manifest.get("retired", [])}:
        raise ValueError(f"Candidate {candidate_id} has already been published or retired.")
    cohorts = admission_metadata(manifest, entries, "approval-preview")
    outgoing = sorted(entries, key=lambda entry: admission_sort_key(entry, cohorts))[:max(0, len(entries) + 1 - MAX_ACTIVE_CARDS)]
    outgoing_ids = {entry["id"] for entry in outgoing}
    surviving_keys = {key for entry in entries if entry["id"] not in outgoing_ids for key in entry["objectKeys"].values()}
    planned = [{
        "id": entry["id"], "cardVersion": entry["cardVersion"],
        "exclusiveKeys": sorted(set(entry["objectKeys"].values()) - surviving_keys),
        "sharedKeys": sorted(set(entry["objectKeys"].values()) & surviving_keys),
    } for entry in outgoing]
    preview = {
        "schemaVersion": "retirement-preview-1",
        "baseGeneration": pointer["generation"],
        "basePointerSha256": hashlib.sha256((artifact / "base-catalog/published.json").read_bytes()).hexdigest(),
        "baseEntryCount": len(entries), "activeCardLimit": MAX_ACTIVE_CARDS,
        "candidateId": candidate_id, "plannedRetirements": planned,
    }
    (artifact / "retirement-preview.json").write_bytes((json.dumps(preview, indent=2) + "\n").encode())
    print(json.dumps(preview, indent=2))


if __name__ == "__main__":
    main()
