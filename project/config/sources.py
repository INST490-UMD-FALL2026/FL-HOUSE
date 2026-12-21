"""Lists the raw data sources the pipeline uses, with each one's download link, local file path and
county codes. It also finds the local copy of a source, using the newest download if there is
one.
"""

from __future__ import annotations
import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(os.environ.get("FLHOUSE_REPO_ROOT", Path(__file__).resolve().parents[2]))
RAW = Path(__file__).resolve().parents[1] / "data" / "raw"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_ROOT = Path(os.environ.get("FLHOUSE_DATA_ROOT", PROJECT_ROOT / "data"))


@dataclass(frozen=True)
class AcquireSpec:
    candidates: tuple[str, ...]
    filename: str | None = None


@dataclass(frozen=True)
class Source:
    id: str
    title: str
    url: str | None
    local_path: Path
    kind: str
    county: str | None = None
    dor_county_code: int | None = None
    fips: str | None = None
    as_of_label: str | None = None
    cadence: str | None = None
    acquire: AcquireSpec | None = None


SOURCES: dict[str, Source] = {
    "dor-nal-duval": Source(
        id="dor-nal-duval",
        title="Florida DOR 2026 preliminary NAL — Duval (county 26)",
        url="https://floridarevenue.com/property/dataportal/Documents/PTO%20Data%20Portal/Tax%20Roll%20Data%20Files/NAL/2026P/Duval%2026%20Preliminary%20NAL%202026.zip",
        local_path=RAW / "dor-preliminary-2026-09-28" / "duval_26_2026P_NAL.zip",
        kind="nal",
        county="duval",
        dor_county_code=26,
        fips="12031",
        as_of_label="2026 roll",
        cadence="annual",
        acquire=AcquireSpec(
            candidates=(
                "https://floridarevenue.com/property/dataportal/Documents/PTO%20Data%20Portal/Tax%20Roll%20Data%20Files/NAL/2026F/Duval%2026%20Final%20NAL%202026.zip",
                "https://floridarevenue.com/property/dataportal/Documents/PTO%20Data%20Portal/Tax%20Roll%20Data%20Files/NAL/2026P/Duval%2026%20Preliminary%20NAL%202026.zip",
            ),
            filename="duval_nal_2026.zip",
        ),
    ),
    "dor-nal-leon": Source(
        id="dor-nal-leon",
        title="Florida DOR 2026 preliminary NAL — Leon (county 47)",
        url="https://floridarevenue.com/property/dataportal/Documents/PTO%20Data%20Portal/Tax%20Roll%20Data%20Files/NAL/2026P/Leon%2047%20Preliminary%20NAL%202026.zip",
        local_path=RAW / "dor-preliminary-2026-09-28" / "leon_47_2026P_NAL.zip",
        kind="nal",
        county="leon",
        dor_county_code=47,
        fips="12073",
        as_of_label="2026 roll",
        cadence="annual",
        acquire=AcquireSpec(
            candidates=(
                "https://floridarevenue.com/property/dataportal/Documents/PTO%20Data%20Portal/Tax%20Roll%20Data%20Files/NAL/2026F/Leon%2047%20Final%20NAL%202026.zip",
                "https://floridarevenue.com/property/dataportal/Documents/PTO%20Data%20Portal/Tax%20Roll%20Data%20Files/NAL/2026P/Leon%2047%20Preliminary%20NAL%202026.zip",
            ),
            filename="leon_nal_2026.zip",
        ),
    ),
    "duval-parcels": Source(
        id="duval-parcels",
        title="Duval property appraiser extract — derived parcels (September 1 as-of)",
        url=None,
        local_path=RAW / "duval-county-derived-2026-09-28" / "parcels_duval.csv",
        kind="parcels",
        county="duval",
        dor_county_code=26,
        fips="12031",
        as_of_label="September 1",
        cadence="monthly",
    ),
    "tiger-tracts": Source(
        id="tiger-tracts",
        title="Census TIGER/Line 2024 tract boundaries — Florida",
        url="https://www2.census.gov/geo/tiger/TIGER2024/TRACT/tl_2024_12_tract.zip",
        local_path=RAW / "census-2026-09-28" / "tiger" / "tl_2024_12_tract.shp",
        kind="geo",
        cadence="annual",
        acquire=AcquireSpec(
            candidates=("https://www2.census.gov/geo/tiger/TIGER2024/TRACT/tl_2024_12_tract.zip",),
            filename="tl_2024_12_tract.zip",
        ),
    ),
    "acs-2024-5yr-tracts": Source(
        id="acs-2024-5yr-tracts",
        title="ACS 2020-2024 5-year tract estimates — Duval + Leon (extracted per-table CSVs)",
        url="https://www2.census.gov/programs-surveys/acs/summary_file/2024/table-based-SF/data/5YRData/",
        local_path=RAW / "census-2026-09-28" / "summary_file" / "tracts_12031_12073",
        kind="acs",
        cadence="annual",
        as_of_label="2020-2024 5-year",
    ),
    "sunbiz-corp": Source(
        id="sunbiz-corp",
        title="Florida Sunbiz quarterly corporate data (cordata.zip, fixed-width cor records)",
        url="https://dos.sunbiz.org/data-definitions/cor.html",
        local_path=RAW / "sunbiz-2026-09-28" / "quarterly" / "cordata.zip",
        kind="sunbiz",
        cadence="quarterly",
        as_of_label="2026-07-10 quarterly",
    ),
    "duval-owner-lines": Source(
        id="duval-owner-lines",
        title="Duval property appraiser extract — owner lines",
        url=None,
        local_path=RAW / "duval-county-derived-2026-09-28" / "owner_lines_duval.csv",
        kind="owner_lines",
        county="duval",
        dor_county_code=26,
        fips="12031",
        as_of_label="September 1",
        cadence="monthly",
    ),
}
DOR_COUNTY_TO_FIPS: dict[int, str] = {26: "12031", 47: "12073"}


def resolve_local(source: Source) -> Path:
    if source.acquire is not None:
        from pipeline.acquire.fetch import latest_snapshot

        latest = latest_snapshot(source.id)
        if latest is not None:
            day, manifest = latest
            candidate = day / manifest["filename"]
            if candidate.exists():
                return candidate
    return source.local_path


def get(source_id: str) -> Source:
    try:
        return SOURCES[source_id]
    except KeyError as exc:
        raise KeyError(f"unknown source {source_id!r}; known: {sorted(SOURCES)}") from exc
