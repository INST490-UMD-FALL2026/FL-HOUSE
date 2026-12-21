"""Reads a Florida Department of Revenue property roll (NAL) zip file row by row and converts the
columns we use into typed fields. It also cleans parcel IDs and takes each parcel's Census tract
from its census block number.
"""

from __future__ import annotations
import csv
import io
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from config import sources, use_codes

FIELD_MAP: dict[str, str] = {
    "CO_NO": "dor_county_code",
    "PARCEL_ID": "parcel_id_raw",
    "ASMNT_YR": "assessment_year",
    "DOR_UC": "dor_use_code",
    "JV": "just_value",
    "AV_SD": "assessed_value",
    "LND_VAL": "land_value",
    "ACT_YR_BLT": "year_built",
    "TOT_LVG_AREA": "living_area",
    "NO_RES_UNTS": "units",
    "OWN_NAME": "owner_name_raw",
    "OWN_ADDR1": "owner_mailing_address",
    "OWN_CITY": "owner_mailing_city",
    "OWN_STATE": "owner_mailing_state",
    "OWN_ZIPCD": "owner_mailing_zip",
    "PHY_ADDR1": "situs_address",
    "CENSUS_BK": "census_block",
    "EXMPT_01": "homestead_exemption",
    "JV_HMSTD": "homestead_just_value",
}


@dataclass(frozen=True)
class NalRow:
    dor_county_code: int
    parcel_id_raw: str
    assessment_year: int | None
    dor_use_code: str | None
    just_value: float | None
    assessed_value: float | None
    land_value: float | None
    year_built: int | None
    living_area: int | None
    units: int | None
    owner_name_raw: str | None
    owner_mailing_city: str | None
    owner_mailing_state: str | None
    owner_mailing_zip: str | None
    situs_address: str | None
    census_block: str | None
    source_row_locator: str
    owner_mailing_address: str | None = None
    homestead_exemption: float | None = None
    homestead_just_value: float | None = None


def _to_int(raw: str | None) -> int | None:
    if raw is None:
        return None
    value = raw.strip()
    if not value:
        return None
    try:
        return int(float(value))
    except ValueError:
        return None


def _to_float(raw: str | None) -> float | None:
    if raw is None:
        return None
    value = raw.strip().replace(",", "")
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _clean(raw: str | None) -> str | None:
    if raw is None:
        return None
    value = raw.strip()
    return value or None


def normalize_parcel_id(raw: str, county: str) -> str:
    value = raw.strip().upper()
    if county == "leon":
        return " ".join(value.split(" "))
    return value.replace(" ", "")


def tract_geoid_from_census_block(block: str | None) -> str | None:
    if not block:
        return None
    digits = block.strip()
    if not digits.isdigit() or len(digits) < 11:
        return None
    return digits[:11]


def iter_nal_rows(zip_path: Path, county: str) -> Iterator[tuple[NalRow, str | None]]:
    with zipfile.ZipFile(zip_path) as archive:
        member = next((n for n in archive.namelist() if n.lower().endswith(".csv")), None)
        if member is None:
            raise ValueError(f"no CSV inside {zip_path}")
        with archive.open(member) as fh:
            text = io.TextIOWrapper(fh, encoding="utf-8-sig", newline="")
            reader = csv.DictReader(text)
            for locator, raw in enumerate(reader, start=1):
                mapped = {field: raw.get(col) for col, field in FIELD_MAP.items()}
                county_code = _to_int(mapped["dor_county_code"])
                if not county_code:
                    raise ValueError(f"{zip_path.name}: row {locator} has no CO_NO county code")
                row = NalRow(
                    dor_county_code=county_code,
                    parcel_id_raw=(mapped["parcel_id_raw"] or "").strip(),
                    assessment_year=_to_int(mapped["assessment_year"]),
                    dor_use_code=_clean(mapped["dor_use_code"]),
                    just_value=_to_float(mapped["just_value"]),
                    assessed_value=_to_float(mapped["assessed_value"]),
                    land_value=_to_float(mapped["land_value"]),
                    year_built=_to_int(mapped["year_built"]),
                    living_area=_to_int(mapped["living_area"]),
                    units=_to_int(mapped["units"]),
                    owner_name_raw=_clean(mapped["owner_name_raw"]),
                    owner_mailing_city=_clean(mapped["owner_mailing_city"]),
                    owner_mailing_state=_clean(mapped["owner_mailing_state"]),
                    owner_mailing_zip=_clean(mapped["owner_mailing_zip"]),
                    situs_address=_clean(mapped["situs_address"]),
                    census_block=_clean(mapped["census_block"]),
                    source_row_locator=f"row:{locator}",
                    owner_mailing_address=_clean(mapped["owner_mailing_address"]),
                    homestead_exemption=_to_float(mapped["homestead_exemption"]),
                    homestead_just_value=_to_float(mapped["homestead_just_value"]),
                )
                yield (row, mapped["dor_use_code"])
