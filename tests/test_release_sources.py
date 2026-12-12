import copy
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts.release_sources import INFRA, load_manifest, verify_checkout, verify_compose


def git(path, *args):
    return subprocess.check_output(
        ["git", "-C", str(path), *args], text=True, stderr=subprocess.STDOUT
    ).strip()


class ReleaseManifestTests(unittest.TestCase):
    def test_committed_manifest_is_consistent(self):
        repos, pins = load_manifest(INFRA)
        self.assertEqual(set(repos), set(pins))
        self.assertEqual(pins["infra"]["commit"], "self")

    def test_moving_ref_is_not_a_release_pin(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copyfile(INFRA / "repos.lock.json", root / "repos.lock.json")
            release = json.loads((INFRA / "system.release.json").read_text())
            release["repositories"]["stell-ai"]["commit"] = "main"
            (root / "system.release.json").write_text(json.dumps(release))
            with self.assertRaisesRegex(ValueError, "full commit SHA"):
                load_manifest(root)

    def test_inventory_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copyfile(INFRA / "system.release.json", root / "system.release.json")
            inventory = json.loads((INFRA / "repos.lock.json").read_text())
            inventory["repositories"][0]["repo"] = "https://github.com/other/infra.git"
            (root / "repos.lock.json").write_text(json.dumps(inventory))
            with self.assertRaisesRegex(ValueError, "disagree"):
                load_manifest(root)


class ComposeReleaseTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        base = Path(work.name)
        files = {
            "infra": ["system.release.json"],
            "stellcodex": ["frontend/Dockerfile", "backend/Dockerfile.backend", "backend/Dockerfile.worker"],
            "stell-ai": ["Dockerfile"],
            "orchestra": ["Dockerfile"],
        }
        self.pins = {}
        for name, filenames in files.items():
            path = base / name
            path.mkdir()
            git(path, "init", "-q")
            for filename in filenames:
                file = path / filename
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(f"{name}:{filename}\n")
            git(path, "add", ".")
            git(path, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.com",
                "commit", "-qm", "Add fixture files")
            self.pins[name] = {"commit": git(path, "rev-parse", "HEAD")}
        self.infra = base / "infra"
        self.product = base / "stellcodex"
        self.services = {name: {} for name in ("postgres", "redis", "minio")}
        for service, path, filename in [
            ("frontend", "stellcodex", "frontend/Dockerfile"),
            ("backend", "stellcodex/backend", "Dockerfile.backend"),
            ("worker", "stellcodex/backend", "Dockerfile.worker"),
            ("stellai", "stell-ai", "Dockerfile"),
            ("orchestra", "orchestra", "Dockerfile"),
        ]:
            self.services[service] = {"build": {"context": str(base / path), "dockerfile": filename}}

    def test_verified_model_resolves_all_four_commits(self):
        self.assertEqual(
            verify_compose(self.services, self.infra, self.pins),
            {name: pin["commit"] for name, pin in self.pins.items()},
        )

    def test_missing_required_service_is_rejected(self):
        model = copy.deepcopy(self.services)
        del model["worker"]
        with self.assertRaisesRegex(ValueError, "missing: worker"):
            verify_compose(model, self.infra, self.pins)

    def test_different_dockerfile_is_rejected(self):
        model = copy.deepcopy(self.services)
        model["backend"]["build"]["dockerfile"] = "Dockerfile.worker"
        with self.assertRaisesRegex(ValueError, "unexpected Dockerfile"):
            verify_compose(model, self.infra, self.pins)

    def test_wrong_commits_and_dirty_checkouts_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "expected"):
            verify_checkout(self.product, "0" * 40)
        (self.product / "frontend/Dockerfile").write_text("local change")
        with self.assertRaisesRegex(ValueError, "not clean"):
            verify_compose(self.services, self.infra, self.pins)


if __name__ == "__main__":
    unittest.main()
