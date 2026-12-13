"""Put the brain page (ui/show.html) and the report data it reads into one folder that any static host can serve.

    python -m ui.show -o site [--scan-api https://...modal.run] && python -m http.server -d site

The page holds no store data. When it opens it fetches data/index.json and data/<slug>/report.json, the files
web/build_data.py writes for the web app, so both surfaces show the same scans and runs. Only the JSON is copied:
the page draws no pictures of the stores. With --scan-api (the address `modal deploy human/modal_web.py` prints) the
folder also gets data/try.json, which turns on the page's "Scan this store" button.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
from pathlib import Path

_PAGE = Path(__file__).with_name("show.html")
_DATA = Path(__file__).resolve().parents[1] / "web" / "public" / "data"


def assemble(out: Path, data: Path = _DATA, scan_api: str = "") -> Path:
    if not (data / "index.json").is_file():
        raise SystemExit(f"No index.json in {data}. Run web/build_data.py first.")
    (out / "data").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(_PAGE, out / "index.html")
    shutil.copyfile(data / "index.json", out / "data" / "index.json")
    for report in data.glob("*/report.json"):
        (out / "data" / report.parent.name).mkdir(exist_ok=True)
        for f in [report, *report.parent.glob("proof.json"), *report.parent.glob("*.jpg")]:  # the before/after images too
            shutil.copyfile(f, out / "data" / report.parent.name / f.name)
    try_file = out / "data" / "try.json"
    if scan_api:
        try_file.write_text(json.dumps({"api": scan_api.rstrip("/")}))
    else:
        try_file.unlink(missing_ok=True)  # an old folder must not keep a button that leads nowhere
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("-o", "--out", default="site", help="folder to write (index.html and data/)")
    ap.add_argument("--data", default=str(_DATA), help="folder holding index.json and <slug>/report.json")
    ap.add_argument("--scan-api", default=os.environ.get("LEGIBLE_SCAN_API", ""),
                    help="address of the scan service (human/modal_web.py); turns on the scan button. Default: $LEGIBLE_SCAN_API")
    a = ap.parse_args()
    print(assemble(Path(a.out).resolve(), Path(a.data), a.scan_api))


if __name__ == "__main__":
    main()
