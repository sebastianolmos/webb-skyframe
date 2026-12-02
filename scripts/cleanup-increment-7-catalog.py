"""Resume retirement cleanup from a durable R2 receipt after publication."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
LOCAL_ROOT = ROOT / "downloads/increment-6"
LOCK_PATH = LOCAL_ROOT / ".catalog-publish.lock"
GENERATION = re.compile(r"^[a-z0-9][a-z0-9._-]{0,99}$")
RESOURCE_KEY = re.compile(r"^(?:observation|photo|sky|orbit)/[a-z0-9][a-z0-9_-]{0,99}/[a-f0-9]{64}/[A-Za-z0-9._-]{1,80}$")
KINDS = ("observation", "photo", "sky", "orbit")


def digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def json_bytes(value: dict[str, Any]) -> bytes:
    return (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


class ObjectStore:
    def __init__(self, local_path: Path | None) -> None:
        self.local_path = local_path
        if local_path is None:
            import boto3
            from botocore.config import Config

            account = os.environ["CLOUDFLARE_ACCOUNT_ID"]
            self.bucket = os.environ.get("WEBB_SKYFRAME_R2_BUCKET") or "webb-skyframe-bucket"
            self.client = boto3.client(
                "s3", endpoint_url=f"https://{account}.r2.cloudflarestorage.com",
                aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
                aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
                region_name="auto",
                config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 4, "mode": "standard"}),
            )

    def get(self, key: str) -> bytes:
        if self.local_path is not None:
            return (self.local_path / key).read_bytes()
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def put(self, key: str, payload: bytes) -> None:
        if self.local_path is not None:
            destination = self.local_path / key
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(payload)
            return
        self.client.put_object(Bucket=self.bucket, Key=key, Body=payload, ContentType="application/json; charset=utf-8")

    def delete(self, key: str) -> bool:
        if self.local_path is not None:
            path = self.local_path / key
            present = path.is_file()
            path.unlink(missing_ok=True)
            return present
        from botocore.exceptions import ClientError

        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
        except ClientError as error:
            code = str(error.response.get("Error", {}).get("Code", ""))
            status = int(error.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0))
            if code in {"NoSuchKey", "NotFound", "404"} or status == 404:
                return False
            raise
        self.client.delete_object(Bucket=self.bucket, Key=key)
        return True


def read_json(store: ObjectStore, key: str, maximum: int = 4_000_000) -> tuple[dict[str, Any], bytes]:
    payload = store.get(key)
    if len(payload) > maximum:
        raise ValueError(f"Object exceeds read limit: {key}")
    value = json.loads(payload)
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {key}")
    return value, payload


def current_catalog(store: ObjectStore) -> tuple[dict[str, Any], str, dict[str, Any]]:
    pointer, pointer_bytes = read_json(store, "catalog/published.json", 16_384)
    pointer_sha = digest(pointer_bytes)
    manifest_sha = pointer.get("manifestSha256")
    if not isinstance(manifest_sha, str) or not re.fullmatch(r"[a-f0-9]{64}", manifest_sha) or pointer.get("manifestKey") != f"catalog/{manifest_sha}.json":
        raise ValueError("Current catalog pointer has an invalid manifest reference.")
    manifest, manifest_bytes = read_json(store, pointer["manifestKey"])
    if digest(manifest_bytes) != manifest_sha or manifest.get("generation") != pointer.get("generation") or not isinstance(manifest.get("entries"), list):
        raise ValueError("Current catalog manifest does not match the pointer.")
    return pointer, pointer_sha, manifest


def verify_publication_history(store: ObjectStore, current: dict[str, Any], current_sha: str, target_sha: str) -> None:
    generation = current.get("generation")
    visited: set[str] = set()
    while current_sha != target_sha:
        if not isinstance(generation, str) or not GENERATION.fullmatch(generation) or generation in visited or len(visited) >= 5000:
            raise ValueError("Could not trace the current catalog back to the retirement generation.")
        visited.add(generation)
        record, _ = read_json(store, f"collector/retirement/{generation}.json", 1_000_000)
        if record.get("schemaVersion") != "retirement-cleanup-1" or record.get("generation") != generation or record.get("pointerSha256") != current_sha:
            raise ValueError(f"Publication history is inconsistent at {generation}.")
        generation = record.get("baseGeneration")
        current_sha = record.get("basePointerSha256")


def clean(store: ObjectStore, generation: str, grace_seconds: int, interrupt_during_grace: bool, fail_after_deletes: int) -> dict[str, Any]:
    receipt, _ = read_json(store, f"collector/retirement/{generation}.json", 1_000_000)
    if receipt.get("schemaVersion") != "retirement-cleanup-1" or receipt.get("generation") != generation:
        raise ValueError("Retirement receipt does not match the requested generation.")
    pointer, pointer_sha, manifest = current_catalog(store)
    verify_publication_history(store, pointer, pointer_sha, receipt["pointerSha256"])
    retired_pairs = {(item["id"], item["cardVersion"]) for item in manifest.get("retired", [])}
    candidates: set[str] = set()
    for retired in receipt.get("retired", []):
        if (retired["id"], retired["cardVersion"]) not in retired_pairs:
            raise ValueError("A retired card is missing from the current manifest.")
        for kind in KINDS:
            key = retired["objectKeys"][kind]
            if not isinstance(key, str) or not RESOURCE_KEY.fullmatch(key) or not key.startswith(f"{kind}/"):
                raise ValueError("Retirement receipt has an invalid resource key.")
            candidates.add(key)

    status_key = f"collector/retirement/{generation}.status.json"
    status = {"schemaVersion": "retirement-cleanup-status-1", "generation": generation,
              "state": "pending", "candidateCount": len(candidates), "deletedCount": 0}
    store.put(status_key, json_bytes(status))
    if candidates:
        if interrupt_during_grace:
            raise RuntimeError("Injected local interruption during the grace interval.")
        time.sleep(grace_seconds)

    current_pointer, latest_sha, latest_manifest = current_catalog(store)
    verify_publication_history(store, current_pointer, latest_sha, receipt["pointerSha256"])
    active_keys = {entry["objectKeys"][kind] for entry in latest_manifest["entries"] for kind in KINDS}
    exclusive = sorted(candidates - active_keys)
    deleted = 0
    for key in exclusive:
        # A writer outside the normal lock must not make this snapshot stale.
        _, before_delete_sha, _ = current_catalog(store)
        if before_delete_sha != latest_sha:
            raise RuntimeError("Catalog pointer changed during cleanup. Retry against the new generation.")
        if store.delete(key):
            deleted += 1
        status["deletedCount"] = deleted
        store.put(status_key, json_bytes(status))
        if fail_after_deletes and deleted >= fail_after_deletes:
            raise RuntimeError("Injected local deletion failure.")

    status["state"] = "complete"
    status["keptSharedCount"] = len(candidates & active_keys)
    store.put(status_key, json_bytes(status))
    return {"result": "PASS", "generation": generation, "graceSeconds": grace_seconds if candidates else 0,
            "candidateCount": len(candidates), "exclusiveCount": len(exclusive), "deletedCount": deleted,
            "keptSharedCount": len(candidates & active_keys)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generation", required=True)
    parser.add_argument("--local-store", type=Path)
    parser.add_argument("--lock-held", action="store_true", help="internal: publisher already holds the catalog writer lock")
    parser.add_argument("--grace-seconds", type=int, default=60)
    parser.add_argument("--interrupt-during-grace", action="store_true")
    parser.add_argument("--fail-after-deletes", type=int, default=0)
    args = parser.parse_args()

    if not GENERATION.fullmatch(args.generation) or not 0 <= args.grace_seconds <= 300:
        parser.error("Invalid generation or grace duration.")
    if args.local_store is None and (args.grace_seconds != 60 or args.interrupt_during_grace or args.fail_after_deletes):
        parser.error("Remote cleanup requires 60 seconds and does not permit failure injection.")
    if args.fail_after_deletes < 0:
        parser.error("Deletion failure count must be nonnegative.")
    local_path = args.local_store.resolve() if args.local_store else None
    if local_path is not None and (not local_path.is_relative_to(LOCAL_ROOT.resolve()) or not local_path.is_dir()):
        parser.error("Local store must be an existing directory under downloads/increment-6/.")

    lock_created = False
    try:
        if not args.lock_held:
            fd = os.open(LOCK_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"pid={os.getpid()}\n".encode())
            os.close(fd)
            lock_created = True
        result = clean(ObjectStore(local_path), args.generation, args.grace_seconds,
                       args.interrupt_during_grace, args.fail_after_deletes)
        print(json.dumps(result, sort_keys=True))
        return 0
    except Exception as error:
        print(f"Retirement cleanup pending for {args.generation}: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    finally:
        if lock_created:
            LOCK_PATH.unlink()


if __name__ == "__main__":
    raise SystemExit(main())
