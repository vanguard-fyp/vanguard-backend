"""Build the push worker's Lambda zip (python3.12, x86_64) on any OS.

    uv run --no-project python cloud/push_worker/build_lambda.py
    -> cloud/push_worker/dist/push-worker.zip

Dependencies are downloaded as Linux wheels (``--python-platform``), so this
works from Windows too. Needs ``uv`` on PATH.
"""

from __future__ import annotations

import shutil
import subprocess
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUILD = HERE / "build"
DIST = HERE / "dist"
ZIP = DIST / "push-worker.zip"
SOURCES = ["main.py", "lambda_function.py"]
SKIP_DIRS = {"__pycache__", "tests"}


def main() -> None:
    shutil.rmtree(BUILD, ignore_errors=True)
    DIST.mkdir(exist_ok=True)
    subprocess.run(
        ["uv", "pip", "install", "--quiet", "--target", str(BUILD),
         "--python-platform", "x86_64-manylinux2014", "--python-version", "3.12",
         "--only-binary", ":all:", "-r", str(HERE / "requirements-lambda.txt")],
        check=True,
    )
    for name in SOURCES:
        shutil.copy2(HERE / name, BUILD / name)

    # Reproducible zip: fixed timestamps/permissions and sorted entries, so the
    # same code always gives the same hash (Terraform only redeploys on change).
    ZIP.unlink(missing_ok=True)
    with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in sorted(BUILD.rglob("*"), key=lambda p: p.relative_to(BUILD).as_posix()):
            rel = path.relative_to(BUILD)
            if path.is_file() and not SKIP_DIRS.intersection(rel.parts) and path.suffix != ".pyc":
                info = zipfile.ZipInfo(rel.as_posix(), date_time=(1980, 1, 1, 0, 0, 0))
                info.external_attr = 0o644 << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(info, path.read_bytes(), compresslevel=9)
    shutil.rmtree(BUILD, ignore_errors=True)
    print(f"{ZIP} ({ZIP.stat().st_size / 1_048_576:.1f} MB)")


if __name__ == "__main__":
    main()
