"""Check the final two-architecture selection before the signing job."""
import copy
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("dual", Path(__file__).with_name("combine-plans.py"))
dual = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dual)


class DualPlanTests(unittest.TestCase):
    def test_exact_pair(self):
        for app in dual.producer.APPS:
            app_id = "org.nextks." + app
            for arch in ("aarch64", "x86_64"):
                args = (app_id, "1.0.1", "1" * 40, arch)
                bundle = {"asset": f"{app_id}-1.0.1-{arch}.flatpak", "ref": f"app/{app_id}/{arch}/stable",
                          "commit": "a" * 64, "runtime": {"ref": f"runtime/org.kde.Platform/{arch}/6.11"},
                          "requiredExtensions": []}
                plan = {"schemaVersion": 2, "appId": app_id, "version": args[1], "revision": args[2],
                        "bundles": {arch: bundle}}
                self.assertEqual(dual.verify_entry(*args, plan), bundle)
                for field, value in (("revision", "2" * 40), ("version", "1.0.2"), ("schemaVersion", 1),
                                     ("appId", "different"), ("bundles", {"foreign": bundle})):
                    with self.assertRaises(ValueError):
                        dual.verify_entry(*args, {**plan, field: value})
                for field, value in (("asset", "../wrong"), ("commit", "HEAD"), ("ref", "wrong"),
                                     ("runtime", {"ref": "wrong"}), ("requiredExtensions", ["missing"])):
                    sample = copy.deepcopy(plan)
                    sample["bundles"][arch][field] = value
                    with self.assertRaises(ValueError):
                        dual.verify_entry(*args, sample)


if __name__ == "__main__":
    unittest.main()
