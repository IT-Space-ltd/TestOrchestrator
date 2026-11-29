#!/usr/bin/env python3
"""Install the optional Kaleido runtime wheels into a selected site-packages.

This is deliberately separate from the required installer: TestOrchestrator
runs without Kaleido, and Chrome/Chromium is never downloaded or bundled.
"""
import argparse
import hashlib
import sys
import zipfile
from pathlib import Path

WHEELS = {
    "kaleido-1.5.2-py3-none-any.whl": "758ae0712881f3ecfa7bac10fdd4eff9597f6561d34b4802d6225191cca1bb17",
    "choreographer-1.4.0-py3-none-any.whl": "8acba7ce8e912e1193628eea5bbfd76ac3d63328e3195b2527c04675f16780f7",
    "logistro-2.0.1-py3-none-any.whl": "06ffa127b9fb4ac8b1972ae6b2a9d7fde57598bf5939cd708f43ec5bba2d31eb",
    "platformdirs-4.14.5-py3-none-any.whl": "8e778c6fa421516f4d3369449f8df3b0e1b72c0e0005fe88e3ec772d0a14e750",
    "simplejson-4.3.0-py3-none-any.whl": "48d5d79d723300b49f18bbd88d786c0410cc58b869c121024a132e2e49f9cf35",
    "packaging-26.3-py3-none-any.whl": "d7193f7c8e4e93f444fde0262bf90af30e16fa0ad0ad44cb553c87339b23cd1c",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--site-packages", required=True,
                        help="target application site-packages directory")
    parser.add_argument("--check", action="store_true",
                        help="only verify that kaleido is importable in the target")
    args = parser.parse_args()
    target = Path(args.site_packages).resolve()
    if not target.is_dir():
        raise SystemExit(f"site-packages directory does not exist: {target}")
    if args.check:
        sys.path.insert(0, str(target))
        try:
            import kaleido  # noqa: F401
        except Exception as exc:
            raise SystemExit(f"Kaleido is not installed correctly: {exc}")
        print("optional Kaleido installation is importable")
        return 0
    root = Path(__file__).resolve().parent.parent
    wheel_dir = root / "3rdparty" / "optional-wheels" / "kaleido"
    for name, expected in WHEELS.items():
        wheel = wheel_dir / name
        if not wheel.is_file():
            raise SystemExit(f"missing optional wheel: {wheel}")
        digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
        if digest != expected:
            raise SystemExit(f"SHA-256 mismatch for {name}: {digest}")
    for name in WHEELS:
        with zipfile.ZipFile(wheel_dir / name) as archive:
            archive.extractall(target)
    print(f"installed optional Kaleido wheels into {target}")
    print("install or select Chrome/Chromium separately; it is not bundled")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
