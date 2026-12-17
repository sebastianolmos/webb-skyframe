import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from prepare_render_version_catalog import DOWNLOADS_ROOT, card_version, prepare_generation


def sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


class PrepareRenderVersionCatalogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(dir=DOWNLOADS_ROOT)
        self.root = Path(self.temporary.name)
        self.base = self.root / "base"
        self.base.mkdir()
        self.output = self.root / "output"
        self.observation = {
            "schemaVersion": "real-exposure-1",
            "product": {"id": "toy-a"},
            "versions": {"render": "real-card-1"},
        }
        self.observation_bytes = (json.dumps(self.observation, indent=2) + "\n").encode()
        observation_sha = sha256(self.observation_bytes)
        self.entry = {
            "id": "toy-a",
            "cardVersion": "",
            "versions": {
                "schema": "real-exposure-1",
                "data": "real-sky-1",
                "render": "real-card-1",
                "filter": "visual-filter-1",
                "catalog": "cohort-a",
            },
            "objectKeys": {
                "observation": f"observation/toy-a/{observation_sha}/observation.json",
                "photo": f"photo/toy-a/{'a' * 64}/photo.png",
                "sky": f"sky/toy-a/{'b' * 64}/sky.json",
                "orbit": f"orbit/toy-a/{'c' * 64}/orbit.json",
            },
            "digests": {
                "observation": {"bytes": len(self.observation_bytes), "sha256": observation_sha},
                "photo": {"bytes": 12, "sha256": "a" * 64},
                "sky": {"bytes": 12, "sha256": "b" * 64},
                "orbit": {"bytes": 12, "sha256": "c" * 64},
            },
            "alt": "Synthetic catalog fixture",
            "entryTime": "2025-01-01T00:00:00Z",
            "admissionGeneration": "cohort-a",
        }
        self.entry["cardVersion"] = card_version(self.entry)
        self.manifest = {
            "schemaVersion": "published-catalog-1",
            "generation": "base-generation",
            "renderVersion": "real-card-1",
            "admissionGenerations": ["cohort-a"],
            "entries": [self.entry],
            "retired": [{"id": "retired-a", "cardVersion": "d" * 64}],
        }
        manifest_bytes = (json.dumps(self.manifest, indent=2) + "\n").encode()
        manifest_sha = sha256(manifest_bytes)
        (self.base / "manifests").mkdir()
        (self.base / "manifests" / f"{manifest_sha}.json").write_bytes(manifest_bytes)
        (self.base / "published.json").write_text(json.dumps({
            "schemaVersion": "published-pointer-1",
            "generation": "base-generation",
            "manifestKey": f"catalog/{manifest_sha}.json",
            "manifestSha256": manifest_sha,
        }, indent=2) + "\n", encoding="utf-8")
        object_path = self.base / "objects" / Path(self.entry["objectKeys"]["observation"])
        object_path.parent.mkdir(parents=True)
        object_path.write_bytes(self.observation_bytes)
        self.observation_path = object_path

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_reversions_cards_without_changing_any_science_dependencies(self) -> None:
        result = prepare_generation(self.base, self.output, "render-generation-b", "real-card-2")

        self.assertEqual(result["result"], "PASS")
        new_pointer = json.loads((self.output / "published.json").read_text(encoding="utf-8"))
        new_manifest = json.loads(
            (self.output / "manifests" / f"{new_pointer['manifestSha256']}.json").read_text(encoding="utf-8")
        )
        new_entry = new_manifest["entries"][0]
        self.assertEqual(new_manifest["renderVersion"], "real-card-2")
        self.assertEqual(new_entry["versions"]["render"], "real-card-2")
        self.assertNotEqual(new_entry["cardVersion"], self.entry["cardVersion"])
        self.assertEqual(new_entry["admissionGeneration"], "cohort-a")
        self.assertEqual(new_manifest["admissionGenerations"], ["cohort-a"])
        self.assertEqual(new_manifest["retired"], self.manifest["retired"])
        self.assertEqual(card_version(new_entry), new_entry["cardVersion"])
        self.assertEqual(new_entry["objectKeys"], self.entry["objectKeys"])
        self.assertEqual(new_entry["digests"], self.entry["digests"])
        self.assertEqual(self.observation_path.read_bytes(), self.observation_bytes)
        self.assertFalse((self.output / "objects").exists())
        receipt = json.loads((self.output / "preparation-receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt["packageType"], "renderer-version-migration-1")
        self.assertEqual(receipt["newObjectCount"], 0)
        self.assertEqual(receipt["baseEntryCount"], 1)

    def test_rejects_a_base_manifest_with_an_incorrect_card_version(self) -> None:
        self.entry["cardVersion"] = "e" * 64
        manifest_bytes = (json.dumps(self.manifest, indent=2) + "\n").encode()
        manifest_sha = sha256(manifest_bytes)
        (self.base / "manifests" / f"{manifest_sha}.json").write_bytes(manifest_bytes)
        (self.base / "published.json").write_text(json.dumps({
            "schemaVersion": "published-pointer-1",
            "generation": "base-generation",
            "manifestKey": f"catalog/{manifest_sha}.json",
            "manifestSha256": manifest_sha,
        }, indent=2) + "\n", encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "base card version"):
            prepare_generation(self.base, self.output, "render-generation-b", "real-card-2")


if __name__ == "__main__":
    unittest.main()
