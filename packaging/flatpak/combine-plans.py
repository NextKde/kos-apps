"""Join two verified, already signed native exports. Never handle private keys."""
import argparse
import base64
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess

spec = importlib.util.spec_from_file_location("producer", Path(__file__).with_name("prepare-bundle.py"))
producer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(producer)


def check(value, message):
    if not value:
        raise ValueError(message)


def verify_entry(app_id, version, revision, arch, release):
    check(release.get("schemaVersion") == 2 and release.get("appId") == app_id and
          release.get("version") == version and release.get("revision") == revision and
          set(release.get("bundles", {})) == {arch}, "Mismatched release identities")
    entry = release["bundles"][arch]
    check(entry["ref"] == f"app/{app_id}/{arch}/stable" and
          entry["asset"] == f"{app_id}-{version}-{arch}.flatpak" and
          re.fullmatch("[0-9a-f]{64}", entry["commit"]) and
          entry["runtime"] == {"ref": f"runtime/org.kde.Platform/{arch}/6.11"} and
          entry["requiredExtensions"] == [], "Incorrect architecture, runtime or extension")
    return entry


def combine(app, root):
    app_id = "org.nextks." + app
    revision = producer.run("git", "rev-parse", "HEAD", capture=True)
    version = Path("VERSION").read_text().strip()
    result = {"schemaVersion": 2, "appId": app_id, "version": version, "revision": revision, "bundles": {}}
    common = (f"{app_id}.app-release.json", f"{app_id}.build-manifest.json",
              f"{app_id}-{revision}-source.tar.gz")
    separate = ("flatpak-metadata.ini", "build-info.json", "runtime-files.txt")
    target = root / "artifacts"
    target.mkdir()
    for arch in ("x86_64", "aarch64"):
        inputs = root / arch / "artifacts"
        plan = json.loads((inputs / f"{app_id}.flatpak-release.json").read_text())
        entry = verify_entry(app_id, version, revision, arch, plan)
        info = json.loads((inputs / f"{app_id}.build-info.json").read_text())
        repo = root / arch / "work/repo"
        check(info["revision"] == revision and info["version"] == version and info["appId"] == app_id,
              "Mismatched source evidence")
        bundle = inputs / entry["asset"]
        source = f"{app_id}.Sources-{version}-{arch}.flatpak"
        check(info["sources"]["ref"] == f"runtime/{app_id}.Sources/{arch}/stable"
              and info["sources"]["asset"] == source, "Unexpected Sources ref")
        for ref, commit in ((entry["ref"], entry["commit"]), (info["sources"]["ref"], info["sources"]["commit"])):
            check(producer.run("ostree", f"--repo={repo}", "rev-parse", ref, capture=True) == commit,
                  "OSTree revision mismatch")
        exact = producer.metadata_plan(repo, app_id, arch)
        check(bundle.stat().st_size == entry["size"] and producer.sha256(bundle) == entry["sha256"]
              and producer.check_bundle_plan(bundle, exact) == entry["installedSize"]
              and exact["metadata"] == base64.b64decode(entry["metadata"], validate=True)
              and exact["metadataSha256"] == entry["metadataSha256"], "Exported bundle or metadata changed")
        result["bundles"][arch] = entry
        materials = f"{app_id}-{version}-{arch}-release-materials.tar.gz"
        for name in (entry["asset"], source, materials, materials + ".sig", *common):
            destination = target / name
            if destination.exists():
                check(name in common and producer.sha256(inputs / name) == producer.sha256(destination),
                      "Common source artifacts changed between architectures")
            else:
                shutil.copyfile(inputs / name, destination)
        for suffix in separate:
            name = f"{app_id}.{suffix}"
            destination = target / (name if arch == "x86_64" else f"{app_id}.{arch}.{suffix}")
            shutil.copyfile(inputs / name, destination)
    (target / f"{app_id}.flatpak-release.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", choices=producer.APPS)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    combine(args.app, args.root)
