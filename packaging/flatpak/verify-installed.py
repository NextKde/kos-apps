"""Offline acceptance for one application on an empty, disposable native CI runner."""
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import time


def get(*args):
    return subprocess.check_output(args, text=True).strip()


def run(*args):
    subprocess.run(args, check=True, timeout=120)


def main(app, path, commit, expected_sha):
    if os.getenv("GITHUB_ACTIONS") != "true" or app not in ("calculator", "calendar", "weather"):
        raise SystemExit("Disposable application CI only")
    app_id = "org.nextks." + app
    arch = get("flatpak", "--default-arch")
    if arch != os.uname().machine or app_id in get("flatpak", "--user", "list", "--app", "--columns=application").splitlines():
        raise SystemExit("Use a clean native runner")
    command = ["flatpak", "--user"]
    install = [*command, "install", "--noninteractive", "--assumeyes", "--no-deps", "--bundle"]
    signed = expected_sha is not None

    def install_exact():
        if signed:
            # The authenticated, origin-free bundle is the only install input.
            # Check both its bytes and the signature on its exact commit.
            evidence = Path(os.environ["NK_VERIFIED_REPO"])
            opt = "--repo=" + str(evidence)
            signed_ref = f"app/{app_id}/{arch}/stable"
            assert get("ostree", opt, "rev-parse", signed_ref) == commit
            proof = get("ostree", opt, "show", "--gpg-verify-remote=publisher", commit)
            assert "Good signature from" in proof and "Primary key ID ADF7411B531A56B4" in proof
            with path.open("rb") as stream:
                assert hashlib.file_digest(stream, "sha256").hexdigest() == expected_sha
        run(*install, path)
        assert get(*command, "info", "--show-commit", app_id) == commit
        if signed:
            print("Installed the exact publisher-verified commit", commit, flush=True)

    install_exact()
    try:
        assert get(*command, "info", "--show-commit", app_id) == commit
        assert get(*command, "info", "--show-ref", app_id) == f"app/{app_id}/{arch}/stable"
        files = Path(get(*command, "info", "--show-location", app_id)) / "files"
        assert (files / "share/applications" / f"{app_id}.desktop").is_file()
        with (files / "bin" / f"kos-{app}").open("rb") as executable:
            header = executable.read(20)
        assert header[:6] == b"\x7fELF\x02\x01"
        assert struct.unpack_from("<H", header, 18)[0] == {"x86_64": 62, "aarch64": 183}[arch]
        proc = subprocess.Popen([*command, "run", "--unshare=network", "--env=QT_QPA_PLATFORM=xcb",
                                 "--env=LIBGL_ALWAYS_SOFTWARE=1", "--env=QSG_RHI_BACKEND=opengl",
                                 "--env=LANG=C.UTF-8", app_id])
        try:
            subprocess.run(["xdotool", "search", "--sync", "--onlyvisible", "--name", app.title()],
                           check=True, timeout=65)
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                time.sleep(1)
                assert proc.poll() is None
                window = get("xdotool", "search", "--onlyvisible", "--name", app.title()).splitlines()[-1]
                pixels = subprocess.check_output(["import", "-silent", "-window", window, "-depth", "8", "rgb:-"],
                                                 timeout=10)
                # A mapped but empty surface is not a successful launch.
                if len(pixels) > 300000 and len(set(pixels)) >= 48:
                    print("Confirmed visible application content", app_id, arch)
                    break
            else:
                raise RuntimeError("Window is still blank")
        finally:
            if proc.poll() is None:
                run("flatpak", "kill", app_id)
                proc.wait(timeout=30)
        marker = Path.home() / ".var/app" / app_id / "data/flatpak-lifecycle-check"
        marker.write_text("fixture")
        run(*command, "uninstall", "--noninteractive", "--assumeyes", app_id)
        assert marker.read_text() == "fixture"
        install_exact()
    finally:
        if app_id in get(*command, "list", "--app", "--columns=application").splitlines():
            run(*command, "uninstall", "--noninteractive", "--assumeyes", app_id)
    assert marker.read_text() == "fixture"
    assert get(*command, "info", "--show-commit", "org.kde.Platform//6.11")
    print("Verified desktop, native ELF, offline launch, reinstall, retained data and runtime:", app_id, arch, commit)


if __name__ == "__main__":
    application, root = sys.argv[1:]
    app_id = "org.nextks." + application
    folder = Path(root)
    arch = get("flatpak", "--default-arch")
    expected_sha = None
    if (folder / "repo").is_dir():
        if os.getenv("NK_VERIFIED_REPO"):
            raise ValueError("Signed acceptance cannot use an unsigned SDK repository")
        repo = "--repo=" + str(folder / "repo")
        identity = get("ostree", repo, "rev-parse", f"app/{app_id}/{arch}/stable")
        bundle = folder / "unsigned.flatpak"
        run("flatpak", "build-bundle", "--arch=" + arch, folder / "repo", bundle, app_id, "stable")
    else:
        plan = json.loads((folder / f"{app_id}.flatpak-release.json").read_text())
        assert plan["revision"] == get("git", "rev-parse", "HEAD") and plan["appId"] == app_id
        assert set(plan["bundles"]) == {"aarch64", "x86_64"} and plan["version"] == Path("VERSION").read_text().strip()
        package = plan["bundles"][arch]
        assert package["asset"] == f"{app_id}-{plan['version']}-{arch}.flatpak"
        bundle = folder / package["asset"]
        expected_sha = package["sha256"]
        if not expected_sha or not os.getenv("NK_VERIFIED_REPO"):
            raise ValueError("Missing signed acceptance evidence")
        identity = package["commit"]
    main(application, bundle, identity, expected_sha)
