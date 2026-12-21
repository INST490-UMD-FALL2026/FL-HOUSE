"""Checks the saved Duval next-seller results (40 summary rows) and writes them, tied to the
current data release, as the JSON file that api/derivation.py serves. The input file's hash must
be given on the command line.
"""

import argparse, copy, hashlib, json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from api.investigation import get_snapshot

CATEGORIES = {
    "individual",
    "business",
    "trust_estate",
    "government",
    "other_organization",
    "unknown",
}
ROW_FIELDS = {
    "scenario",
    "scope",
    "cohort",
    "period",
    "all",
    "without_unknown",
    "categories",
    "usable_recorded_fields",
    "assumption_based_fields",
    "verified_buyers",
    "business_share_all",
    "business_share_without_unknown",
    "stop_reasons_overlapping",
}


def encoded(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def project(receipt, snapshot):
    if receipt["version"] != "next-recorded-seller-sensitivity-v2":
        raise ValueError("Input must use the corrected source-coverage method")
    rows = copy.deepcopy(receipt["rows"])
    seen = set()
    for r in rows:
        if set(r) != ROW_FIELDS or set(r["categories"]) != CATEGORIES:
            raise ValueError("Unsupported aggregate schema")
        key = tuple(r[x] for x in ["scenario", "scope", "cohort", "period"])
        if key in seen:
            raise ValueError("Duplicate aggregate scope")
        seen.add(key)
        if r["scenario"] not in {
            "strict_evidence_only",
            "conditional_unchanged_parcel_assumption",
        } or r["scope"] not in {"all_uses", "retained_current_housing"}:
            raise ValueError("Unsupported analysis scenario")
        for n in (
            [
                r[x]
                for x in [
                    "all",
                    "without_unknown",
                    "usable_recorded_fields",
                    "assumption_based_fields",
                    "verified_buyers",
                ]
            ]
            + list(r["categories"].values())
            + list(r["stop_reasons_overlapping"].values())
        ):
            if type(n) is not int or n < 0:
                raise ValueError("Counts require nonnegative integers")
        if (
            sum(r["categories"].values()) != r["all"]
            or r["all"] - r["categories"]["unknown"] != r["without_unknown"]
        ):
            raise ValueError("Category counts do not add up")
        if (
            not r["without_unknown"] <= r["usable_recorded_fields"] <= r["all"]
            or r["assumption_based_fields"] > r["usable_recorded_fields"]
            or r["verified_buyers"] != 0
        ):
            raise ValueError("Inconsistent recorded-field or verified-buyer counts")
        if r["scenario"] == "strict_evidence_only" and (
            r["usable_recorded_fields"] or r["without_unknown"] or r["assumption_based_fields"]
        ):
            raise ValueError("Parcels with unchecked change history cannot count as strict buyers")
        for field, den in [
            ("business_share_all", r["all"]),
            ("business_share_without_unknown", r["without_unknown"]),
        ]:
            expected = 100 * r["categories"]["business"] / den if den else None
            if r[field] != expected:
                raise ValueError("Incorrect reported share")
    if len(rows) != 40:
        raise ValueError("Expected all 40 rows")
    coverage = {
        k: receipt["resolver"].get(k, 0)
        for k in [
            "raw_sale_occurrences",
            "malformed_sale_width",
            "distinct_excluded_recognized_sale_rows",
            "incomplete_attributable_parcel_keys",
            "unattributable_recognized_sale_occurrences",
            "unrecognized_source_fragment_occurrences",
            "distinct_resolved_source_rows",
        ]
    }
    body = {
        "schema_version": "next-seller-projection-v1",
        "release_id": snapshot.release_id,
        "source_public_projection_sha256": snapshot.source_hashes["investigation"],
        "county": "duval",
        "source_history_sha256": receipt["source"]["sha256"],
        "source_oracle_sha256": receipt["oracle_sha256"],
        "method_version": receipt["version"],
        "source_coverage": coverage,
        "chronology": copy.deepcopy(receipt["chronology"]),
        "analytical_cutoff": copy.deepcopy(receipt["cutoff"]),
        "rows": rows,
        "limits": copy.deepcopy(receipt["limits"]),
        "meaning": "Category taken from the seller field on the next recorded sale; it does not "
        "confirm the legal buyer, a full chain of ownership or a complete legal "
        "history.",
        "denominator": "Distinct valid parcel/book/page sale keys; excluded source rows count "
        "against coverage and are not turned into made-up sale keys.",
        "stop_count_meaning": "Reasons overlap: one sale can stop the chain for several reasons, "
        "so these counts should not be added together.",
        "population_limit": "Housing is chosen by current use, not use at the time of each sale; "
        "periods have unequal lengths and 2026 is partial.",
    }
    body["derivation_id"] = digest(encoded(body))
    return body


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--receipt", type=Path, required=True)
    p.add_argument("--receipt-sha256", required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    raw = args.receipt.read_bytes()
    if digest(raw) != args.receipt_sha256:
        raise ValueError("Input file changed since its hash was recorded")
    body = project(json.loads(raw), get_snapshot())
    out = (json.dumps(body, indent=2, sort_keys=True) + "\n").encode()
    with args.output.open("xb") as f:
        f.write(out)
    print(
        json.dumps(
            {
                "status": "Summary table built; the API does not use it yet",
                "derivation_id": body["derivation_id"],
                "sha256": digest(out),
                "rows": len(body["rows"]),
            }
        )
    )


if __name__ == "__main__":
    main()
