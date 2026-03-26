from __future__ import annotations

import re
import zipfile
from pathlib import Path

import httpx


def _google_drive_download_url(url: str) -> str:
    match = re.search(r"/file/d/([^/]+)/", url)
    if match:
        return f"https://drive.google.com/uc?export=download&id={match.group(1)}"
    return url


def resolve_data_dir(configured_dir: str, data_url: str) -> Path:
    local_dir = Path(configured_dir)
    if local_dir.exists():
        return local_dir

    if not data_url:
        raise FileNotFoundError(
            f"Dataset directory '{configured_dir}' was not found and O2C_DATA_URL is not configured."
        )

    cache_root = Path("/tmp/o2c-data-cache")
    extract_root = cache_root / "extracted"
    extracted_dir = extract_root / "sap-o2c-data"
    if extracted_dir.exists():
        return extracted_dir

    cache_root.mkdir(parents=True, exist_ok=True)
    zip_path = cache_root / "dataset.zip"

    download_url = _google_drive_download_url(data_url)
    with httpx.stream("GET", download_url, timeout=120, follow_redirects=True) as response:
        response.raise_for_status()
        with open(zip_path, "wb") as handle:
            for chunk in response.iter_bytes():
                if chunk:
                    handle.write(chunk)

    with zipfile.ZipFile(zip_path) as archive:
        archive.extractall(extract_root)

    if not extracted_dir.exists():
        raise FileNotFoundError("Downloaded dataset zip did not contain a 'sap-o2c-data' folder.")

    return extracted_dir
