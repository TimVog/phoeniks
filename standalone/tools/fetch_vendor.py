"""Download the vendored frontend assets into src/phoeniks/gui/static/vendor/.

The GUI ships its JavaScript locally rather than loading it from a CDN, so it
runs on a machine with no network. CDN addresses also change over the decades
scientific software stays in use, and a local copy is never stranded. Run this
only to add or refresh a dependency, never as part of starting the server.

    python standalone/tools/fetch_vendor.py

Versions are pinned here. Bumping one is an edit to this file followed by a run,
so the version in the repository is always the version this script names.
"""

from __future__ import annotations

import hashlib
import ssl
import urllib.request
from pathlib import Path

VENDOR = Path(__file__).resolve().parents[2] / "src" / "phoeniks" / "gui" / "static" / "vendor"
CDN = "https://cdn.jsdelivr.net/npm"

# name in vendor/  ->  npm package, version, path inside the package
ASSETS = {
    # Plotly, the basic bundle: scatter, bar and pie. See vendor/README.md before
    # assuming a rendering problem is a bug in our code.
    "plotly-basic.min.js": ("plotly.js-basic-dist-min", "3.7.0", "plotly-basic.min.js"),
    "plotly-LICENSE.txt": ("plotly.js-basic-dist-min", "3.7.0", "LICENSE"),
}


def _ssl_context() -> ssl.SSLContext:
    """Certificates for the download, preferring certifi where it is installed.

    A python.org framework build carries no system trust store of its own, so the
    plain default context fails to verify jsdelivr. certifi ships with pip and is
    almost always present, but the default is a fine fallback on a distribution
    Python that does have a store.
    """
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


def fetch(name: str, package: str, version: str, path: str) -> None:
    url = f"{CDN}/{package}@{version}/{path}"
    with urllib.request.urlopen(url, timeout=60, context=_ssl_context()) as response:
        body = response.read()
    (VENDOR / name).write_bytes(body)
    digest = hashlib.sha256(body).hexdigest()[:16]
    print(f"{name:<24} {len(body)/1e6:6.2f} MB  sha256:{digest}  <- {package}@{version}")


def main() -> None:
    VENDOR.mkdir(parents=True, exist_ok=True)
    for name, (package, version, path) in ASSETS.items():
        fetch(name, package, version, path)


if __name__ == "__main__":
    main()
