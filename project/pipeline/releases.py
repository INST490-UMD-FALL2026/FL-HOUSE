"""Decides which database build the code reads from: the one named in the FLHOUSE_BUILD_ID setting,
or the build marked active in the database. It also stops a build from being changed once it has
been saved as a release.
"""

from __future__ import annotations
import os
import re


def candidate_build() -> str | None:
    value = os.environ.get("FLHOUSE_BUILD_ID")
    if value and (not re.fullmatch("[A-Za-z0-9._-]+", value)):
        raise ValueError("FLHOUSE_BUILD_ID contains invalid characters")
    return value or None


def active_payload(conn) -> dict | None:
    if candidate_build():
        return None
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('product_release')")
        if cur.fetchone()[0] is None:
            raise RuntimeError(
                "No product release is activated; prepare and activate a verified build"
            )
        cur.execute(
            "SELECT r.payload FROM product_release r JOIN product_active a USING (build_id) WHERE "
            "a.singleton"
        )
        row = cur.fetchone()
    if row is None:
        raise RuntimeError("No product release is activated; prepare and activate a verified build")
    return row[0]


def current_build(conn) -> str:
    candidate = candidate_build()
    if candidate:
        return candidate
    return active_payload(conn)["meta"]["parcel_build_id"]


def assert_mutable(conn, build_id: str) -> None:
    with conn.cursor() as cur:
        if not conn.read_only:
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (build_id,))
        cur.execute("SELECT to_regclass('product_release')")
        if cur.fetchone()[0] is None:
            return
        cur.execute("SELECT 1 FROM product_release WHERE build_id=%s", (build_id,))
        if cur.fetchone():
            raise ValueError(
                f"build {build_id} is already a product release and cannot change; use a new build id"
            )
