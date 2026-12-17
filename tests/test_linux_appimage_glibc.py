"""The AppImage's client needs the glibc it was built against (public #1899).
On an older glibc, AppRun says which version it needs instead of the loader's
"version `GLIBC_2.xx' not found", and never starts the client or a brain.
Fakes stand in for the client, the Python and `getconf`."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="AppRun is a POSIX shell script")

ROOT = Path(__file__).resolve().parents[1]
APP_RUN = ROOT / "clients/linux/packaging/AppRun"
RELEASE = ROOT / ".github/workflows/release.yml"
BUILD = ROOT / "clients/linux/packaging/build-appimage.sh"

# The fake python: no libpipewire is needed here (no marker), the port probe
# says no brain is running, starting a brain is recorded.
PYTHON = """#!/bin/sh
case "$*" in
  *freefall.cli*) touch "$TEST_DIR/brain.started" ;;
  *) exit 1 ;;
esac
"""
CLIENT = '#!/bin/sh\ntouch "$TEST_DIR/client.started"\n'
# The fake getconf answers like glibc's, or not at all when TEST_GLIBC is empty.
GETCONF = """#!/bin/sh
[ "$1" = GNU_LIBC_VERSION ] && [ -n "${TEST_GLIBC:-}" ] || exit 1
echo "$TEST_GLIBC"
"""


@pytest.fixture
def appdir(tmp_path):
    (tmp_path / "AppRun").write_text(APP_RUN.read_text())
    (tmp_path / "AppRun").chmod(0o755)
    for name, text in (
        ("python/bin/python3", PYTHON),
        ("usr/bin/freefall-linux", CLIENT),
        ("fakebin/getconf", GETCONF),
    ):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(0o755)
    marker = tmp_path / "usr/share/freefall/min-glibc"
    marker.parent.mkdir(parents=True)
    marker.write_text("2.35\n")
    return tmp_path


def run(appdir, *args, glibc=""):
    env = {
        **os.environ,
        "TEST_DIR": str(appdir),
        "TEST_GLIBC": glibc,
        "PATH": f"{appdir / 'fakebin'}{os.pathsep}{os.environ.get('PATH', '')}",
    }
    return subprocess.run([appdir / "AppRun", *args], env=env, capture_output=True, text=True, timeout=20)


def started(appdir):
    return (appdir / "client.started").exists(), (appdir / "brain.started").exists()


@pytest.mark.parametrize("args", [(), ("client", "--help")])
@pytest.mark.parametrize("have", ["glibc 2.31", "glibc 2.34", "glibc 1.99"])
def test_an_older_glibc_says_which_one_is_needed_and_starts_nothing(appdir, args, have):
    done = run(appdir, *args, glibc=have)
    assert done.returncode == 1
    assert f"needs glibc 2.35 or newer, and this system has {have}." in done.stderr
    assert started(appdir) == (False, False)


@pytest.mark.parametrize("have", ["glibc 2.35", "glibc 2.39", "glibc 2.100", "glibc 3.0"])
def test_the_same_or_a_newer_glibc_starts_the_client(appdir, have):
    done = run(appdir, "client", glibc=have)
    assert done.returncode == 0 and started(appdir)[0]
    assert "glibc" not in done.stderr


@pytest.mark.parametrize("have", ["", "musl 1.2.4", "glibc unknown"])
def test_an_unreadable_glibc_version_leaves_it_to_the_loader(appdir, have):
    done = run(appdir, "client", glibc=have)
    assert done.returncode == 0 and started(appdir)[0]


def test_an_image_without_the_marker_is_not_checked(appdir):
    (appdir / "usr/share/freefall/min-glibc").unlink()
    done = run(appdir, "client", glibc="glibc 2.17")
    assert done.returncode == 0 and started(appdir)[0]


def test_the_brain_alone_does_not_need_the_client_glibc(appdir):
    done = run(appdir, "brain", glibc="glibc 2.17")
    assert done.returncode == 0 and started(appdir) == (False, True)


def test_the_build_records_the_glibc_the_client_needs():
    script = BUILD.read_text()
    assert 'usr/share/freefall/min-glibc"' in script
    assert "FREEFALL_GLIBC_MAX" in script


def test_the_release_builds_the_appimage_on_the_supported_glibc():
    text = RELEASE.read_text()
    job = text[text.index("\n  appimage:") : text.index("\n  msi:")]
    assert "runs-on: ubuntu-22.04" in job
    assert 'FREEFALL_GLIBC_MAX: "2.35"' in job
