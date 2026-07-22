#!/usr/bin/env python3

"""Download the latest DVSA MOT bulk archive using client credentials."""

import argparse
import json
import os
import shutil
import urllib.parse
import urllib.request
from pathlib import Path


API_URL = "https://history.mot.api.gov.uk/v1/trade/vehicles/bulk-download"
REQUIRED_ENV = (
    "DVSA_CLIENT_ID",
    "DVSA_CLIENT_SECRET",
    "DVSA_TOKEN_URL",
    "DVSA_API_KEY",
)


def credential(name):
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing DVSA credential: {name}")
    if not value.isascii():
        raise RuntimeError(
            f"{name} contains non-ASCII characters. Paste only the credential "
            "value, without its label or surrounding explanatory text."
        )
    return value


def request_json(url, headers=None, data=None):
    request = urllib.request.Request(url, headers=headers or {}, data=data)
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def access_token():
    missing = [name for name in REQUIRED_ENV if not os.getenv(name, "").strip()]
    if missing:
        raise RuntimeError("Missing DVSA credentials: " + ", ".join(missing))

    payload = urllib.parse.urlencode({
        "grant_type": "client_credentials",
        "client_id": credential("DVSA_CLIENT_ID"),
        "client_secret": credential("DVSA_CLIENT_SECRET"),
        "scope": os.getenv("DVSA_SCOPE", "https://tapi.dvsa.gov.uk/.default"),
    }).encode("ascii")
    response = request_json(
        credential("DVSA_TOKEN_URL"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data=payload,
    )
    return response["access_token"]


def download(url, destination):
    temporary = destination.with_suffix(destination.suffix + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": "LAMBA-DVSA-importer/1.0"})
    with urllib.request.urlopen(request, timeout=120) as source:
        with temporary.open("wb") as target:
            shutil.copyfileobj(source, target, length=1024 * 1024)
    temporary.replace(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parent / "raw" / "dvsa",
    )
    parser.add_argument(
        "--kind",
        choices=("bulk", "delta"),
        default="delta",
        help="Download the latest full snapshot or latest daily delta.",
    )
    args = parser.parse_args()

    token = access_token()
    manifest = request_json(API_URL, headers={
        "Authorization": f"Bearer {token}",
        "X-API-Key": credential("DVSA_API_KEY"),
    })
    files = manifest.get(args.kind) or []
    if not files:
        raise RuntimeError(f"DVSA returned no {args.kind} files")

    latest = max(files, key=lambda item: item.get("fileCreatedOn", ""))
    filename = Path(latest["filename"]).name
    args.output_dir.mkdir(parents=True, exist_ok=True)
    destination = args.output_dir / filename
    print(f"downloading={filename} bytes={latest.get('fileSize', 'unknown')}")
    download(latest["downloadUrl"], destination)
    print(f"archive={destination}")


if __name__ == "__main__":
    main()
