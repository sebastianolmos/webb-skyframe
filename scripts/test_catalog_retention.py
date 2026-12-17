import contextlib
import hashlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from catalog_retention import admission_metadata, retire_to_limit


def card(card_id: str, cohort: str, exposure_time: str) -> dict:
    return {
        "id": card_id,
        "cardVersion": card_id + "-version",
        "versions": {"catalog": cohort},
        "entryTime": exposure_time,
    }


class CatalogRetentionTests(unittest.TestCase):
    def test_new_approval_retires_oldest_admission_despite_older_exposure(self) -> None:
        old = [card("a", "demo", "2025-01-01"), card("b", "batch", "2024-01-01")]
        new = card("c", "next", "2022-01-01")
        entries = [*old, new]
        cohorts = admission_metadata({"entries": old}, entries, "next")

        active, retired, departing = retire_to_limit(entries, [], cohorts, 2)

        self.assertEqual([entry["id"] for entry in active], ["b", "c"])
        self.assertEqual([entry["id"] for entry in departing], ["a"])
        self.assertEqual(retired, [{"id": "a", "cardVersion": "a-version"}])
        self.assertEqual(new["admissionGeneration"], "next")

    def test_existing_retirements_survive_replay_without_duplicates(self) -> None:
        entries = [card("b", "batch", "2024"), card("c", "next", "2022")]
        base = {"entries": entries, "admissionGenerations": ["demo", "batch", "next"]}
        cohorts = admission_metadata(base, entries, "later")
        prior = [{"id": "a", "cardVersion": "a-version"}]

        active, retired, departing = retire_to_limit(entries, prior, cohorts, 2)

        self.assertEqual([entry["id"] for entry in active], ["b", "c"])
        self.assertEqual(retired, prior)
        self.assertEqual(departing, [])
        self.assertEqual(cohorts, ["demo", "batch", "next"])

    def test_invalid_limit_and_active_retired_collision_fail(self) -> None:
        entries = [card("a", "demo", "2025")]
        cohorts = admission_metadata({"entries": entries}, entries, "next")
        with self.assertRaises(ValueError):
            retire_to_limit(entries, [], cohorts, 0)
        with self.assertRaises(ValueError):
            retire_to_limit(entries, [{"id": "a", "cardVersion": "a-version"}], cohorts, 2)

    def test_preparer_rejects_stale_renderer_and_modified_preview(self) -> None:
        script_path = Path(__file__).with_name("prepare-increment-6-catalog.py")
        spec = importlib.util.spec_from_file_location("catalog_preparer_render_receipt_test", script_path)
        assert spec is not None and spec.loader is not None
        preparer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(preparer)

        with tempfile.TemporaryDirectory() as temporary:
            bundle = Path(temporary)
            outputs = {
                "svg": b"<svg></svg>",
                "png": b"rendered-png-fixture",
            }
            receipt = {"result": "PASS", "renderVersion": preparer.RENDER_VERSION}
            for extension, payload in outputs.items():
                (bundle / f"real-card.{extension}").write_bytes(payload)
                receipt[extension] = {
                    "bytes": len(payload),
                    "sha256": hashlib.sha256(payload).hexdigest(),
                }
            receipt_path = bundle / "render-receipt.json"
            receipt_path.write_text(json.dumps(receipt))

            preparer.validate_render_receipt(bundle, "fixture")
            receipt["renderVersion"] = "real-card-1"
            receipt_path.write_text(json.dumps(receipt))
            with self.assertRaisesRegex(ValueError, "expected 'real-card-2'"):
                preparer.validate_render_receipt(bundle, "fixture")

            receipt["renderVersion"] = preparer.RENDER_VERSION
            receipt_path.write_text(json.dumps(receipt))
            (bundle / "real-card.png").write_bytes(b"modified-png-fixture")
            with self.assertRaisesRegex(ValueError, "PNG does not match its receipt"):
                preparer.validate_render_receipt(bundle, "fixture")

    def test_preparer_entry_point_publishes_two_of_three_synthetic_cards(self) -> None:
        script_path = Path(__file__).with_name("prepare-increment-6-catalog.py")
        spec = importlib.util.spec_from_file_location("catalog_preparer_for_test", script_path)
        assert spec is not None and spec.loader is not None
        preparer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(preparer)

        def synthetic_entry(card_id: str, cohort: str, exposure: str) -> tuple[dict, dict[str, bytes]]:
            payloads = {kind: f"synthetic-{card_id}-{kind}".encode() for kind in ("observation", "photo", "sky", "orbit")}
            digests = {kind: {"sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload)} for kind, payload in payloads.items()}
            keys = {kind: f"{kind}/{card_id}/{digests[kind]['sha256']}/{kind}.json" for kind in payloads}
            card_basis = {"render": "1", **{kind: digests[kind]["sha256"] for kind in payloads}}
            version = hashlib.sha256(json.dumps(card_basis, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            entry = {
                "id": card_id, "cardVersion": version,
                "versions": {"schema": "1", "data": "fixture-1", "render": "1", "filter": "fixture-1", "catalog": cohort},
                "objectKeys": keys, "digests": digests, "alt": card_id, "entryTime": exposure,
            }
            return entry, {keys[kind]: payload for kind, payload in payloads.items()}

        a, a_files = synthetic_entry("a", "cohort-a", "2025-01-01")
        b, b_files = synthetic_entry("b", "cohort-a", "2024-01-01")
        c, c_files = synthetic_entry("c", "generation-c", "2022-01-01")
        a["objectKeys"]["sky"] = b["objectKeys"]["sky"]
        a["digests"]["sky"] = b["digests"]["sky"]
        a_basis = {"render": "1", **{kind: a["digests"][kind]["sha256"] for kind in ("observation", "photo", "sky", "orbit")}}
        a["cardVersion"] = hashlib.sha256(json.dumps(a_basis, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

        with tempfile.TemporaryDirectory(dir=preparer.DEFAULT_OUTPUT_ROOT) as temporary:
            root = Path(temporary)
            base = root / "base"
            output = root / "output"
            initial = {"schemaVersion": "published-catalog-1", "generation": "cohort-a", "renderVersion": "1", "entries": [a, b]}
            initial_bytes = (json.dumps(initial, indent=2) + "\n").encode()
            initial_sha = hashlib.sha256(initial_bytes).hexdigest()
            (base / "manifests").mkdir(parents=True)
            (base / "manifests" / f"{initial_sha}.json").write_bytes(initial_bytes)
            (base / "published.json").write_text(json.dumps({
                "schemaVersion": "published-pointer-1", "generation": "cohort-a",
                "manifestKey": f"catalog/{initial_sha}.json", "manifestSha256": initial_sha,
            }))
            preview_path = Path(__file__).with_name("preview-increment-7-retirement.py")
            preview_spec = importlib.util.spec_from_file_location("retirement_preview_for_test", preview_path)
            assert preview_spec is not None and preview_spec.loader is not None
            previewer = importlib.util.module_from_spec(preview_spec)
            preview_spec.loader.exec_module(previewer)
            artifact = root / "approval-artifact"
            (artifact / "base-catalog" / "manifests").mkdir(parents=True)
            (artifact / "base-catalog" / "published.json").write_bytes((base / "published.json").read_bytes())
            (artifact / "base-catalog" / "manifests" / f"{initial_sha}.json").write_bytes(initial_bytes)
            (artifact / "candidate.json").write_text(json.dumps({"productId": "c"}))
            with patch.object(previewer, "MAX_ACTIVE_CARDS", 2), patch.object(sys, "argv", [str(preview_path), "--artifact-root", str(artifact)]), contextlib.redirect_stdout(io.StringIO()):
                previewer.main()
            preview = json.loads((artifact / "retirement-preview.json").read_text())
            self.assertEqual(preview["baseEntryCount"], 2)
            self.assertEqual([item["id"] for item in preview["plannedRetirements"]], ["a"])
            self.assertEqual(preview["plannedRetirements"][0]["sharedKeys"], [b["objectKeys"]["sky"]])

            approved = {
                "old-published": {"status": "owner-approved", "month": "2026-11", "productId": "a",
                                  "bundle": "downloads/increment-6/prepared/2026-11/missing-historical-bundle"},
                "synthetic": {"status": "owner-approved", "month": "2026-12", "productId": "c", "bundle": "fixture:c"},
            }
            arguments = [str(script_path), "--base-catalog", str(base), "--generation", "generation-c", "--output", str(output)]
            with patch.object(preparer, "MAX_ACTIVE_CARDS", 2), patch.object(preparer, "latest_outcomes", return_value=approved), patch.object(preparer, "prepare_approved_bundle", return_value=(c, c_files)), patch.object(sys, "argv", arguments), contextlib.redirect_stdout(io.StringIO()):
                preparer.main()
                preparer.main()  # Same generation and output must be safe to prepare again.

            pointer = json.loads((output / "published.json").read_text())
            manifest_bytes = (output / "manifests" / f"{pointer['manifestSha256']}.json").read_bytes()
            manifest = json.loads(manifest_bytes)
            receipt = json.loads((output / "preparation-receipt.json").read_text())
            cleanup_bytes = (output / "cleanup-receipt.json").read_bytes()
            cleanup = json.loads(cleanup_bytes)
            self.assertEqual(hashlib.sha256(manifest_bytes).hexdigest(), pointer["manifestSha256"])
            self.assertEqual([entry["id"] for entry in manifest["entries"]], ["b", "c"])
            self.assertEqual(manifest["retired"], [{"id": "a", "cardVersion": a["cardVersion"]}])
            self.assertEqual(receipt["entryCount"], 2)
            self.assertEqual(receipt["newObjectCount"], 4)
            self.assertEqual(receipt["publishedRowsWithoutLocalBundleSkipped"], ["a"])
            self.assertEqual({item["key"] for item in receipt["newObjects"]}, set(c_files))
            self.assertEqual(cleanup["baseEntryCount"], 2)
            self.assertEqual(cleanup["manifestSha256"], pointer["manifestSha256"])
            self.assertEqual(cleanup["pointerSha256"], hashlib.sha256((output / "published.json").read_bytes()).hexdigest())
            self.assertEqual(cleanup["retired"], [{"id": "a", "cardVersion": a["cardVersion"], "objectKeys": a["objectKeys"]}])
            self.assertEqual(receipt["cleanupReceiptSha256"], hashlib.sha256(cleanup_bytes).hexdigest())

            store = root / "store"
            (store / "catalog").mkdir(parents=True)
            (store / "catalog" / "published.json").write_bytes((base / "published.json").read_bytes())
            (store / "catalog" / f"{initial_sha}.json").write_bytes(initial_bytes)
            for key, payload in {**a_files, **b_files}.items():
                destination = store / key
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(payload)
            current_svg = b'<svg xmlns="http://www.w3.org/2000/svg"><text>Card A</text></svg>'
            current_path = store / "state" / "github-current.svg"
            current_path.parent.mkdir()
            current_path.write_bytes(current_svg)

            publisher = Path(__file__).with_name("publish-increment-6-catalog.ps1")
            command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(publisher),
                       "-PackageDirectory", str(output), "-LocalStoreDirectory", str(store), "-GraceSeconds", "2"]
            interrupted = subprocess.run([*command, "-InterruptBeforePointerSwitch"], capture_output=True, text=True)
            self.assertNotEqual(interrupted.returncode, 0, interrupted.stdout)
            self.assertEqual((store / "catalog" / "published.json").read_bytes(), (base / "published.json").read_bytes())
            self.assertTrue((store / "collector" / "retirement" / "generation-c.json").is_file(), interrupted.stdout + interrupted.stderr)
            self.assertEqual((store / "collector" / "retirement" / "generation-c.json").read_bytes(), cleanup_bytes)

            interrupted_grace = subprocess.run([*command, "-InterruptDuringGrace"], capture_output=True, text=True)
            self.assertNotEqual(interrupted_grace.returncode, 0, interrupted_grace.stdout)
            self.assertEqual((store / "catalog" / "published.json").read_bytes(), (output / "published.json").read_bytes())
            for key in a["objectKeys"].values():
                self.assertTrue((store / key).is_file())
            pending_status = json.loads((store / "collector" / "retirement" / "generation-c.status.json").read_text())
            self.assertEqual(pending_status["state"], "pending")

            partially_deleted = subprocess.run([*command, "-InjectDeleteFailureAfter", "1"], capture_output=True, text=True)
            self.assertNotEqual(partially_deleted.returncode, 0, partially_deleted.stdout)
            pending_status = json.loads((store / "collector" / "retirement" / "generation-c.status.json").read_text())
            self.assertEqual(pending_status["state"], "pending")
            self.assertEqual(pending_status["deletedCount"], 1)
            self.assertTrue((store / a["objectKeys"]["sky"]).is_file())

            for retry_number in range(2):
                started = time.monotonic()
                publisher_process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                lock = preparer.DEFAULT_OUTPUT_ROOT / ".catalog-publish.lock"
                deadline = time.monotonic() + 5
                while not lock.is_file() and publisher_process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(lock.is_file())
                self.assertIsNone(publisher_process.poll())
                self.assertTrue((store / a["objectKeys"]["sky"]).is_file())
                stdout, stderr = publisher_process.communicate(timeout=15)
                self.assertEqual(publisher_process.returncode, 0, stdout + stderr)
                self.assertGreaterEqual(time.monotonic() - started, 2)
                self.assertFalse(lock.exists())
                self.assertEqual((store / "catalog" / "published.json").read_bytes(), (output / "published.json").read_bytes())
                cleanup_result = json.loads(stdout.splitlines()[0])
                self.assertEqual(cleanup_result["graceSeconds"], 2)
                self.assertEqual(cleanup_result["deletedCount"], 2 if retry_number == 0 else 0)
                self.assertEqual(cleanup_result["keptSharedCount"], 1)
                for kind, key in a["objectKeys"].items():
                    self.assertEqual((store / key).is_file(), kind == "sky")
                complete_status = json.loads((store / "collector" / "retirement" / "generation-c.status.json").read_text())
                self.assertEqual(complete_status["state"], "complete")
                self.assertEqual(current_path.read_bytes(), current_svg)

            # A later generation can be active when standalone recovery runs.
            newer_manifest = dict(manifest)
            newer_manifest["generation"] = "generation-d"
            newer_manifest["admissionGenerations"] = [*manifest["admissionGenerations"], "generation-d"]
            newer_manifest_bytes = (json.dumps(newer_manifest, indent=2) + "\n").encode()
            newer_manifest_sha = hashlib.sha256(newer_manifest_bytes).hexdigest()
            (store / "catalog" / f"{newer_manifest_sha}.json").write_bytes(newer_manifest_bytes)
            newer_pointer = {"schemaVersion": "published-pointer-1", "generation": "generation-d",
                             "manifestKey": f"catalog/{newer_manifest_sha}.json", "manifestSha256": newer_manifest_sha}
            newer_pointer_bytes = (json.dumps(newer_pointer, indent=2) + "\n").encode()
            newer_receipt = {"schemaVersion": "retirement-cleanup-1", "generation": "generation-d",
                             "pointerSha256": hashlib.sha256(newer_pointer_bytes).hexdigest(),
                             "baseGeneration": "generation-c", "basePointerSha256": cleanup["pointerSha256"]}
            (store / "collector" / "retirement" / "generation-d.json").write_text(json.dumps(newer_receipt))
            (store / "catalog" / "published.json").write_bytes(newer_pointer_bytes)
            cleanup_script = Path(__file__).with_name("cleanup-increment-7-catalog.py")
            standalone = subprocess.run([sys.executable, str(cleanup_script), "--generation", "generation-c",
                                         "--local-store", str(store), "--grace-seconds", "0"], capture_output=True, text=True)
            self.assertEqual(standalone.returncode, 0, standalone.stdout + standalone.stderr)
            self.assertEqual(json.loads(standalone.stdout)["deletedCount"], 0)
            self.assertTrue((store / a["objectKeys"]["sky"]).is_file())

            # The normal under-limit path still publishes with an empty cleanup list.
            under_limit_output = root / "under-limit-output"
            under_limit_store = root / "under-limit-store"
            under_limit_store.mkdir()
            (under_limit_store / "catalog").mkdir()
            (under_limit_store / "catalog" / "published.json").write_bytes((base / "published.json").read_bytes())
            under_limit_arguments = [str(script_path), "--base-catalog", str(base),
                                     "--generation", "generation-under-limit", "--output", str(under_limit_output)]
            with patch.object(preparer, "MAX_ACTIVE_CARDS", 1000), patch.object(preparer, "latest_outcomes", return_value=approved), patch.object(preparer, "prepare_approved_bundle", return_value=(c, c_files)), patch.object(sys, "argv", under_limit_arguments), contextlib.redirect_stdout(io.StringIO()):
                preparer.main()
            under_limit_cleanup = json.loads((under_limit_output / "cleanup-receipt.json").read_text())
            self.assertEqual(under_limit_cleanup["retired"], [])
            under_limit_command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(publisher),
                                   "-PackageDirectory", str(under_limit_output), "-LocalStoreDirectory", str(under_limit_store),
                                   "-SkipExistingDependencyReadback"]
            under_limit_published = subprocess.run(under_limit_command, capture_output=True, text=True)
            self.assertEqual(under_limit_published.returncode, 0, under_limit_published.stdout + under_limit_published.stderr)
            self.assertEqual((under_limit_store / "catalog" / "published.json").read_bytes(), (under_limit_output / "published.json").read_bytes())


if __name__ == "__main__":
    unittest.main()
