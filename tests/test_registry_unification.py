import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools"), str(ROOT / "console/src")]

import keeper
from gateway import GatewayConfig, _file_stamp
from registry import load_registry
from router_research.prepare_registry_unification import KEEPER_ONLY, assemble, compare, load_snapshot


class RegistryUnificationTest(unittest.TestCase):
    def setUp(self):
        self.gateway = json.loads((ROOT / "src/registry.json").read_text())
        self.keeper = copy.deepcopy(self.gateway)
        base = self.gateway["models"][0]
        self.extras = [
            {**base, "id": name, "model": f"synthetic-unify-{index}", "enabled": True}
            for index, name in enumerate(sorted(KEEPER_ONLY))
        ]
        self.keeper["models"].extend(self.extras)

    def test_union_preserves_gateway_order_and_every_keeper_field(self):
        report = compare(self.gateway, self.keeper)
        draft = assemble(self.gateway, self.keeper, report)
        self.assertEqual(draft["models"], self.gateway["models"] + self.extras)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "candidate.json"
            output.write_text(json.dumps(draft))
            registry = load_registry(output)
            self.assertEqual(len(registry.entries), 181)
            self.assertEqual(sum(entry.enabled for entry in registry.entries), 116)

    def test_shared_fields_require_explicit_resolution(self):
        row = self.keeper["models"][0]
        row["enabled"] = not row.get("enabled", True)
        report = compare(self.gateway, self.keeper)
        self.assertEqual(report["shared_entry_changed_fields"], {row["id"]: ["enabled"]})
        with self.assertRaisesRegex(ValueError, "Review the conflicts"):
            assemble(self.gateway, self.keeper, report)
        draft = assemble(self.gateway, self.keeper, report, keep_gateway_on_conflict=True)
        self.assertEqual(draft["models"][0], self.gateway["models"][0])

    def test_keeper_only_set_drift_stops_assembly(self):
        self.keeper["models"].pop()
        report = compare(self.gateway, self.keeper)
        with self.assertRaisesRegex(ValueError, "differs from the verified eleven"):
            assemble(self.gateway, self.keeper, report)

    def test_duplicate_provider_model_rejected_by_registry_loader(self):
        draft = assemble(self.gateway, self.keeper, compare(self.gateway, self.keeper))
        base = draft["models"][0]
        draft["models"][-1].update(provider=base["provider"], model=base["model"])
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "candidate.json"
            output.write_text(json.dumps(draft))
            with self.assertRaisesRegex(ValueError, "duplicate"):
                load_snapshot(output)

    def test_scoped_gateway_path_and_atomic_keeper_publish_and_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            canonical = root / "registry.json"
            canonical.write_text(json.dumps(self.gateway))
            canonical.chmod(0o640)
            before = canonical.read_bytes()
            stamp = _file_stamp(canonical)
            with (
                patch.dict("os.environ", {"SOVEREIGN_REGISTRY_PATH": str(canonical)}),
                patch.multiple(keeper, REGISTRY=canonical, DATA=root / "keeper", ATOMIC_REGISTRY=True),
            ):
                self.assertEqual(GatewayConfig().resolved_registry_path(), canonical)
                keeper.update_registry(lambda models: models.extend(self.extras))
            self.assertNotEqual(_file_stamp(canonical)[:2], stamp[:2])
            self.assertEqual(canonical.stat().st_mode & 0o777, 0o640)
            self.assertEqual(len(load_registry(canonical).entries), 181)
            backups = list((root / "keeper/backups").glob("registry-*.json"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_bytes(), before)

    def test_keeper_validation_failure_preserves_published_inode(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            canonical = root / "registry.json"
            canonical.write_text(json.dumps(self.gateway))
            before = canonical.read_bytes()
            stamp = _file_stamp(canonical)
            with patch.multiple(keeper, REGISTRY=canonical, DATA=root / "keeper", ATOMIC_REGISTRY=True):
                with self.assertRaises(ValueError):
                    keeper.update_registry(lambda models: models.append(models[0]))
            self.assertEqual(_file_stamp(canonical), stamp)
            self.assertEqual(canonical.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
