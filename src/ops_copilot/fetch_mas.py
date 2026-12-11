"""Download the public MAS guidance PDFs used by the demo into data/mas/.

Run once, then `python -m ops_copilot.ingest --reset` so they land in the `mas` namespace:

    python -m ops_copilot.fetch_mas

The PDFs are not committed: they are MAS's documents and the script keeps the repo small.
A response that is not a real PDF (for example an HTML maintenance or block page) is
rejected and nothing is written, so ingest never sees a fake ".pdf".
"""

# In plain English: downloads three public MAS regulation PDFs and checks each one really is a PDF.
from __future__ import annotations

import argparse
import sys
import urllib.request
from pathlib import Path

from ops_copilot.config import get_settings

# File name to save as -> web address on the MAS website.
MAS_PDFS: dict[str, str] = {
    # Notice PSN02: AML/CFT for payment service providers (incl. DPT travel rule), as amended 30 Jun 2025
    "mas-notice-psn02.pdf":
        "https://www.mas.gov.sg/-/media/amld-amendments---30-june-2025/mas-notice-psn02.pdf",
    # Guidelines to Notice PSN02
    "guidelines-to-mas-notice-psn02.pdf":
        "https://www.mas.gov.sg/-/media/amld-amendments---30-june-2025/guidelines-to-mas-notice-psn02.pdf",
    # Information paper: AML/CFT supervisory expectations for DPT service providers
    "information-paper-amlcft-dptsps.pdf":
        "https://www.mas.gov.sg/-/media/information-paper-on-amlcft-supervisory-expectations-for-dptsps.pdf",
}

USER_AGENT = "Mozilla/5.0 (ops-copilot demo; fetch_mas)"


class NotAPdfError(RuntimeError):
    pass


# Every real PDF starts with the bytes '%PDF-'. Anything else (e.g. an error web page) is rejected.
def check_pdf(data: bytes, url: str) -> None:
    if not data.startswith(b"%PDF-"):
        head = data[:200].decode("utf-8", errors="replace").lower()
        hint = " (looks like an HTML page: the site may be in maintenance or blocking this network)" \
            if "<html" in head or "<!doctype" in head else ""
        raise NotAPdfError(f"{url} did not return a PDF{hint}")


def fetch(url: str, timeout: float = 60.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/pdf,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (fixed https URLs)
        return resp.read()


# Downloads each file, skips ones already present, and counts failures without stopping early.
def download_all(dest: Path, force: bool = False) -> int:
    dest.mkdir(parents=True, exist_ok=True)
    failures = 0
    for name, url in MAS_PDFS.items():
        out = dest / name
        if out.exists() and not force:
            print(f"skip   {name} (already present)")
            continue
        try:
            data = fetch(url)
            check_pdf(data, url)
        except Exception as exc:  # report every file, then exit non-zero
            failures += 1
            print(f"FAIL   {name}: {exc}", file=sys.stderr)
            continue
        out.write_bytes(data)
        print(f"ok     {name} ({len(data) / 1024:.0f} KB)")
    return failures


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--force", action="store_true", help="re-download files that already exist")
    args = ap.parse_args(argv)
    s = get_settings()
    failures = download_all(s.path(s.data.mas_dir), force=args.force)
    if failures:
        print(f"{failures} file(s) failed. Open the URLs in a browser and save them into "
              f"{s.data.mas_dir}/ with the names above.", file=sys.stderr)
        return 1
    print("Done. Now run: python -m ops_copilot.ingest --reset")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
