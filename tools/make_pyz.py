#!/usr/bin/env python3
"""make_pyz.py — build merakiplus-installer.pyz, the one-file installer (a Python zipapp of tools/merakiplus.py).

    python3 tools/make_pyz.py OUT.pyz

For people without git or bash (Windows): with Python 3.8+ installed, double-click it — or `python3 OUT.pyz` — and it
asks for everything (guided mode); with options it is the same CLI as tools/merakiplus.py (`install --ip ADDR ...`). It
holds no binaries: it installs the release it belongs to (v<VERSION>), downloading the files from that tag and checking
them against the pinned hashes and the release's signed manifest, exactly like a standalone install.sh.

Byte-reproducible, because it is a release asset that tools/sign_release.py rebuilds from the release commit and compares
before signing: stored (uncompressed, so no zlib version matters), fixed timestamps and permissions, fixed order.
"""
import pathlib
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
NAME = "merakiplus-installer.pyz"
SHEBANG = b"#!/usr/bin/env python3\n"
MAIN = b"""\
import sys
if sys.version_info < (3, 8):
    sys.exit("The Meraki+ installer needs Python 3.8 or newer (https://www.python.org/downloads/).")
import merakiplus
sys.exit(merakiplus.main())
"""


def build(out, root=ROOT):
    """Write the zipapp to `out` from root/tools/merakiplus.py. Same inputs -> same bytes, on any OS / Python 3.8+."""
    members = [("__main__.py", MAIN), ("merakiplus.py", (pathlib.Path(root) / "tools" / "merakiplus.py").read_bytes())]
    with open(out, "wb") as f:
        f.write(SHEBANG)
        with zipfile.ZipFile(f, "w", zipfile.ZIP_STORED) as z:
            for name, data in members:
                zi = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                zi.create_system = 3                     # "Unix" everywhere (the default depends on the building OS)
                zi.external_attr = 0o100644 << 16
                zi.compress_type = zipfile.ZIP_STORED
                z.writestr(zi, data)
    pathlib.Path(out).chmod(0o755)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(f"usage: {sys.argv[0]} OUT.pyz")
    build(sys.argv[1])
