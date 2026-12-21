"""Rebuilds the Postgres database from the saved source files into a new, separately named
database, without downloading anything. It copies the needed code and inputs to a new folder,
runs the four database build steps offline, and compares the new tables and schema with the main
database.
"""

from __future__ import annotations
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))
from scripts import rebuild_candidate as safe

TABLES = (
    "parcel",
    "owner_observation",
    "exception",
    "snapshot",
    "entity_candidate",
    "owner_link",
    "tract_acs",
    "tract_burden",
)
SCHEMA_TABLES = (*TABLES, "county_registry")
SOCKET = "/run/postgresql"
BUILD = "2026-11-10-dor-2026f"
WORKSPACE_SHA = "0fb5d7440f623bcb38d58e7fd3894d330087c6643ba6eb28b375a4a7e901da8e"
EXCLUDED = {
    "parcel": ["parcel_sk", "created_at", "retrieved_at"],
    "owner_observation": ["observation_id", "created_at"],
    "exception": ["exception_id", "created_at"],
    "snapshot": ["retrieved_at"],
    "entity_candidate": ["candidate_id", "created_at"],
    "owner_link": ["link_id", "candidate_id", "created_at"],
    "tract_acs": ["created_at", "retrieved_at"],
    "tract_burden": ["created_at"],
}
CHILD = "from pathlib import Path\nimport importlib, json, os, sys, resource, time\nsys.path.insert(0,str(Path(__file__).resolve().parent))\nimport psycopg\nfrom pipeline import db\nexpected=os.environ['FLHOUSE_DSN']\nname=os.environ['FLHOUSE_REBUILD_DB']\noid=int(os.environ['FLHOUSE_REBUILD_OID'])\noriginal=psycopg.connect\ndef guarded(dsn=None,*args,**kwargs):\n    if args or kwargs or dsn != expected: raise RuntimeError('Only the explicit new rebuild DSN is permitted')\n    conn=original(expected)\n    with conn.cursor() as cur:\n        cur.execute(\"SELECT current_database(),oid FROM pg_database WHERE datname=current_database()\")\n        actual=cur.fetchone()\n    conn.rollback()\n    if actual != (name,oid): conn.close();raise RuntimeError('Rebuild database identity mismatch')\n    return conn\npsycopg.connect=guarded\ndef project_connect(dsn=None):return guarded(dsn or db.DEFAULT_DSN)\ndb.connect=project_connect\nwith project_connect(expected) as conn:pass\nprint(json.dumps({'verified_database':name,'oid':oid,'stage':sys.argv[1],'python_version':sys.version,'psycopg_version':getattr(psycopg,'__version__','unknown')}),flush=True)\nif sys.argv[1] not in {'db.build','db.build_entities','db.build_tier_c','db.build_acs'}:raise RuntimeError('Unsupported rebuild stage')\nstarted=time.monotonic()\ntry:\n    outcome=importlib.import_module(sys.argv[1]).main(sys.argv[2:])\nfinally:\n    usage=resource.getrusage(resource.RUSAGE_SELF)\n    print('REBUILD_RESOURCE '+json.dumps({'peak_rss_kib':usage.ru_maxrss,'user_cpu_seconds':usage.ru_utime,'system_cpu_seconds':usage.ru_stime,'elapsed_seconds':time.monotonic()-started,'scope':'Python stage process; excludes shared PostgreSQL server'}),flush=True)\nraise SystemExit(outcome)\n"


def database_name(value):
    if not re.fullmatch("fl_house_rebuild_[a-z0-9_]{8,44}", value):
        raise ValueError(
            "Use a new uniquely named fl_house_rebuild_ database (lowercase "
            "letters/digits/underscores)"
        )
    return value


def dsn(name):
    database_name(name)
    return f"dbname={name} host={SOCKET} connect_timeout=10"


@contextmanager
def file_at(root_fd, relative):
    sequence = safe.parts(relative)
    fd = os.dup(root_fd)
    try:
        for part in sequence[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        child = os.open(sequence[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(child, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError("Only regular source files")
            yield stream
    finally:
        os.close(fd)


def hash_at(fd, path):
    h = hashlib.sha256()
    size = 0
    with file_at(fd, path) as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
            size += len(chunk)
    return (h.hexdigest(), size)


def copy_at(source_fd, relative, target_fd):
    sequence = safe.parts(relative)
    parent = (
        safe.mkdir_at(target_fd, str(Path(relative).parent))
        if len(sequence) > 1
        else os.dup(target_fd)
    )
    try:
        output = os.open(
            Path(relative).name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            384,
            dir_fd=parent,
        )
        h = hashlib.sha256()
        size = 0
        with os.fdopen(output, "wb") as dest, file_at(source_fd, relative) as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                dest.write(chunk)
                h.update(chunk)
                size += len(chunk)
        return {"path": relative, "sha256": h.hexdigest(), "bytes": size}
    finally:
        os.close(parent)


def input_plan(project):
    from config import sources

    workspace = project / "dist/flhouse-workspace.json"
    if safe.digest(workspace.read_bytes()) != WORKSPACE_SHA:
        raise ValueError("Saved workspace changed since it was recorded")
    value = json.loads(workspace.read_text())
    snapshots = value["meta"]["snapshots"]
    paths = set()
    source_records = []
    with safe.directory(project.parent) as repo:
        for snapshot in snapshots:
            source = sources.get(snapshot["source_id"])
            selected = sources.resolve_local(source)
            if selected.is_dir():
                combined = hashlib.sha256()
                files = sorted(selected.glob("*.csv"))
                for path in files:
                    rel = str(path.relative_to(project.parent))
                    combined.update(path.name.encode())
                    with file_at(repo, rel) as stream:
                        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                            combined.update(chunk)
                    paths.add(rel)
                digest = combined.hexdigest()
            else:
                rel = str(selected.relative_to(project.parent))
                digest, _ = hash_at(repo, rel)
                paths.add(rel)
                if source.acquire is not None:
                    manifest = selected.parent / "manifest.json"
                    record = json.loads(manifest.read_text())
                    if record.get("filename") != selected.name or record.get("sha256") != digest:
                        raise ValueError("Acquisition manifest mismatch")
                    paths.add(str(manifest.relative_to(project.parent)))
            if digest != snapshot["archive_sha256"]:
                raise ValueError(f"Saved input differs from the recorded snapshot: {source.id}")
            source_records.append(
                {
                    "source_id": source.id,
                    "snapshot_id": snapshot["snapshot_id"],
                    "sha256": digest,
                    "path": str(selected.relative_to(project.parent)),
                }
            )
        paths.add("project/data/raw/census-2026-09-28/vrt/B25070_12.csv.zip")
        for folder in ("db", "pipeline", "config"):
            paths.update(
                str(p.relative_to(project.parent)) for p in (project / folder).rglob("*.py")
            )
        paths.add("project/db/schema.sql")
        paths.update(
            str(p.relative_to(project.parent)) for p in (project / "db/migrations").glob("*.sql")
        )
        paths.update(
            "project/" + p
            for p in (
                "pyproject.toml",
                "uv.lock",
                "dist/flhouse-workspace.json",
                "scripts/rebuild_candidate.py",
                "analysis/rebuild/database.py",
            )
        )
        entries = [
            {
                "path": path,
                "sha256": hash_at(repo, path)[0],
                "bytes": (project.parent / path).stat().st_size,
            }
            for path in sorted(paths)
        ]
    return {"sources": source_records, "files": entries, "workspace_sha256": WORKSPACE_SHA}


def schema_metadata_digest(columns, constraints, indexes):
    structural_columns = sorted([tuple(row[:2]) + tuple(row[3:]) for row in columns])
    return {
        "sha256": safe.digest(json.dumps([columns, constraints, indexes], default=str).encode()),
        "structural_sha256": safe.digest(
            json.dumps(
                [structural_columns, sorted(constraints), sorted(indexes)], default=str
            ).encode()
        ),
        "column_positions": {f"{row[0]}.{row[1]}": row[2] for row in columns},
        "tables": list(SCHEMA_TABLES),
        "present_tables": sorted({row[0] for row in columns}),
        "columns": len(columns),
        "constraints": len(constraints),
        "indexes": len(indexes),
    }


def compare_schema(candidate, baseline):
    positions = candidate["column_positions"]
    old = baseline["column_positions"]
    return {
        "exact_schema_matches": candidate["sha256"] == baseline["sha256"],
        "structural_schema_matches": candidate["structural_sha256"]
        == baseline["structural_sha256"],
        "column_order_differences": [
            {
                "column": key,
                "baseline_position": old.get(key),
                "candidate_position": positions.get(key),
            }
            for key in sorted(set(old) | set(positions))
            if old.get(key) != positions.get(key)
        ],
    }


def schema_digest(conn):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT c.table_name,c.column_name,c.ordinal_position,c.data_type,c.udt_name,c.is_nullable,c.column_default,pg_catalog.format_type(a.atttypid,a.atttypmod) FROM information_schema.columns c JOIN pg_namespace n ON n.nspname=c.table_schema JOIN pg_class t ON t.relnamespace=n.oid AND t.relname=c.table_name JOIN pg_attribute a ON a.attrelid=t.oid AND a.attname=c.column_name WHERE c.table_schema='public' AND c.table_name=ANY(%s) ORDER BY c.table_name,c.ordinal_position",
            (list(SCHEMA_TABLES),),
        )
        columns = cur.fetchall()
        cur.execute(
            "SELECT c.relname,x.conname,pg_get_constraintdef(x.oid) FROM pg_constraint x JOIN "
            "pg_class c ON c.oid=x.conrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE "
            "n.nspname='public' AND c.relname=ANY(%s) ORDER BY c.relname,x.conname",
            (list(SCHEMA_TABLES),),
        )
        constraints = cur.fetchall()
        cur.execute(
            "SELECT tablename,indexname,indexdef FROM pg_indexes WHERE schemaname='public' AND "
            "tablename=ANY(%s) ORDER BY tablename,indexname",
            (list(SCHEMA_TABLES),),
        )
        indexes = cur.fetchall()
    return schema_metadata_digest(columns, constraints, indexes)


def fingerprints(conn, snapshot_ids):
    from psycopg import sql

    result = {}
    for table in TABLES:
        if table in ("parcel", "owner_link"):
            where = sql.SQL("t.build_id=%s")
            params = (BUILD,)
        else:
            where = sql.SQL("t.snapshot_id=ANY(%s)")
            params = (snapshot_ids,)
        expression = sql.SQL("to_jsonb(t)-{}::text[]").format(sql.Literal(EXCLUDED[table]))
        join = sql.SQL("")
        if table == "owner_link":
            join = sql.SQL(" LEFT JOIN entity_candidate e ON e.candidate_id=t.candidate_id ")
            expression = sql.SQL(
                "({}) || jsonb_build_object('candidate_identity',CASE WHEN e.candidate_id IS NULL "
                "THEN NULL ELSE "
                "jsonb_build_object('snapshot_id',e.snapshot_id,'match_key',e.match_key,'cor_number',e.cor_number) END)"
            ).format(expression)
        order = {
            "parcel": "t.county,t.parcel_id,t.snapshot_id",
            "owner_link": "t.county,t.parcel_id,t.match_key",
            "entity_candidate": "t.snapshot_id,t.match_key,t.cor_number",
            "tract_acs": "t.tract_geoid",
            "tract_burden": "t.tract_geoid",
            "snapshot": "t.snapshot_id",
        }.get(table, "1")
        query = sql.SQL("SELECT ({})::text FROM {} t {} WHERE {} ORDER BY {}").format(
            expression, sql.Identifier(table), join, where, sql.SQL(order)
        )
        h = hashlib.sha256()
        count = 0
        with conn.cursor(name="rebuild_" + table) as cur:
            cur.itersize = 1000
            cur.execute(query, params)
            for row in cur:
                h.update(row[0].encode())
                h.update(b"\n")
                count += 1
        result[table] = {
            "rows": count,
            "semantic_sha256": h.hexdigest(),
            "excluded_generated_fields": EXCLUDED[table],
        }
    return result


def readonly_fingerprint(name, snapshot_ids):
    import psycopg

    with psycopg.connect(f"dbname={name} host={SOCKET} connect_timeout=10") as conn:
        conn.read_only = True
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        with conn.cursor() as cur:
            cur.execute("SELECT current_database()")
            assert cur.fetchone()[0] == name
        return {"schema": schema_digest(conn), "tables": fingerprints(conn, snapshot_ids)}


def create_new(name):
    import psycopg
    from psycopg import sql

    database_name(name)
    with psycopg.connect(
        f"dbname=postgres host={SOCKET} connect_timeout=10", autocommit=True
    ) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname=%s", (name,))
            if cur.fetchone():
                raise ValueError("Database already exists; choose a new name")
            cur.execute(
                "SELECT pg_encoding_to_char(encoding),datcollate,datctype FROM pg_database WHERE "
                "datname='fl_house_dev'"
            )
            encoding, collate, ctype = cur.fetchone()
            cur.execute(
                sql.SQL(
                    "CREATE DATABASE {} TEMPLATE template0 ENCODING {} LC_COLLATE {} LC_CTYPE {}"
                ).format(
                    sql.Identifier(name),
                    sql.Literal(encoding),
                    sql.Literal(collate),
                    sql.Literal(ctype),
                )
            )
            cur.execute("SELECT oid FROM pg_database WHERE datname=%s", (name,))
            return cur.fetchone()[0]


def build_output_identity(project):
    root = project / "data/build"
    if not root.exists():
        return {}
    with safe.directory(root) as fd:
        return {
            str(p.relative_to(root)): hash_at(fd, str(p.relative_to(root)))[0]
            for p in sorted(root.rglob("*"))
            if p.is_file() or p.is_symlink()
        }


def tier_report_identity(project):
    path = "data/build/tier-c-report.json"
    if not (project / path).exists() and (not (project / path).is_symlink()):
        return None
    with safe.directory(project) as fd:
        sha, size = hash_at(fd, path)
    return {"path": path, "sha256": sha, "bytes": size}


def registry_state(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('public.county_registry')")
        if cur.fetchone()[0] is None:
            return {"present": False, "rows": []}
        cur.execute(
            "SELECT county,county_fips,dor_county_code FROM county_registry ORDER BY county"
        )
        return {"present": True, "rows": [list(r) for r in cur.fetchall()]}


def run(project, destination, name, *, schema_reference=None):
    import psycopg

    database_name(name)
    project = Path(os.path.abspath(project))
    destination = Path(os.path.abspath(destination))
    if destination == project or project in destination.parents:
        raise ValueError("Isolated output must be outside project")
    plan = input_plan(project)
    snapshots = [s["snapshot_id"] for s in plan["sources"]]
    before = readonly_fingerprint("fl_house_dev", snapshots)
    original_build_outputs = build_output_identity(project)
    original_tier_report = tier_report_identity(project)
    result = {
        "status": "failed",
        "scope": "Database rebuilt from saved source files; nothing downloaded and no release "
        "changed",
        "database": name,
        "database_created": False,
        "source_plan": plan,
        "child_launcher_sha256": safe.digest(CHILD.encode()),
        "accepted_before": before,
        "original_data_build_before": original_build_outputs,
        "original_tier_report_before": original_tier_report,
        "commands": [],
        "started_at": datetime.now(timezone.utc).isoformat(),
    }
    with safe.directory(destination.parent) as parent:
        os.mkdir(destination.name, 448, dir_fd=parent)
        fd = os.open(destination.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    logs = venv = socket_fd = build_output_fd = report_output_fd = None
    try:
        with safe.directory(project.parent) as repo:
            for entry in plan["files"]:
                copied = copy_at(repo, entry["path"], fd)
                if copied != entry:
                    raise RuntimeError("Source changed while copying; no DB created")
        safe.write_at(fd, "project/rebuild_stage.py", CHILD.encode())
        logs = safe.mkdir_at(fd, "logs")
        build_output_fd = safe.mkdir_at(fd, "project/data/build")
        report_output_fd = safe.mkdir_at(fd, "project/data/intermediate")
        os.close(safe.mkdir_at(fd, "project/.venv"))
        with safe.directory(project / ".venv") as v:
            venv = os.dup(v)
        with safe.directory(Path(SOCKET)) as sock:
            socket_fd = os.dup(sock)
        result.update(database_creation_attempted=True, database_created=None)
        oid = create_new(name)
        result.update(database_created=True, database_oid=oid)
        safe.write_at(
            fd,
            "database-created.json",
            (
                json.dumps(
                    {
                        "database": name,
                        "oid": oid,
                        "created_by": "analysis/rebuild/database.py",
                        "policy": "Kept for inspection; not dropped, reused or activated "
                        "automatically",
                    }
                )
                + "\n"
            ).encode(),
        )
        with psycopg.connect(dsn(name)) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'"
                )
                assert cur.fetchone()[0] == 0
        source_map = {s["source_id"]: s for s in plan["sources"]}
        registry = source_map["sunbiz-corp"]
        acs = source_map["acs-2024-5yr-tracts"]
        commands = [
            [
                "db.build",
                "--apply-schema",
                "--snapshot",
                BUILD,
                "--source",
                "dor-nal-duval",
                "--source",
                "dor-nal-leon",
            ],
            [
                "db.build_entities",
                "--build",
                BUILD,
                "--snapshot",
                registry["snapshot_id"],
                "--zip",
                safe.MOUNT + "/" + registry["path"],
            ],
            ["db.build_tier_c", "--build", BUILD],
            [
                "db.build_acs",
                "--snapshot",
                acs["snapshot_id"].rsplit("--", 1)[0],
                "--parcel-build",
                BUILD,
            ],
        ]
        for index, command in enumerate(commands):
            argv = [
                "/usr/bin/bwrap",
                "--die-with-parent",
                "--ro-bind",
                "/",
                "/",
                "--unshare-net",
                "--unshare-pid",
                "--proc",
                "/proc",
                "--dev",
                "/dev",
                "--tmpfs",
                "/home",
                "--tmpfs",
                "/root",
                "--tmpfs",
                "/run",
                "--tmpfs",
                "/tmp",
                "--dir",
                safe.MOUNT,
                "--ro-bind",
                f"/proc/self/fd/{fd}",
                safe.MOUNT,
                "--ro-bind",
                f"/proc/self/fd/{venv}",
                safe.MOUNT + "/project/.venv",
                "--bind",
                f"/proc/self/fd/{build_output_fd}",
                safe.MOUNT + "/project/data/build",
                "--bind",
                f"/proc/self/fd/{report_output_fd}",
                safe.MOUNT + "/project/data/intermediate",
                "--dir",
                SOCKET,
                "--ro-bind",
                f"/proc/self/fd/{socket_fd}",
                SOCKET,
                "--clearenv",
                "--setenv",
                "PATH",
                "/usr/bin:/bin",
                "--setenv",
                "HOME",
                "/tmp",
                "--setenv",
                "LANG",
                "C.UTF-8",
                "--setenv",
                "FLHOUSE_DSN",
                dsn(name),
                "--setenv",
                "FLHOUSE_REBUILD_DB",
                name,
                "--setenv",
                "FLHOUSE_REBUILD_OID",
                str(oid),
                "--setenv",
                "FLHOUSE_RAW",
                safe.MOUNT + "/project/data/raw",
                "--chdir",
                safe.MOUNT + "/project",
                "--",
                safe.MOUNT + "/project/.venv/bin/python",
                "-I",
                "-B",
                safe.MOUNT + "/project/rebuild_stage.py",
                *command,
                "--dsn",
                dsn(name),
            ]
            handles = []
            try:
                for suffix in ("stdout", "stderr", "resources"):
                    handles.append(
                        os.open(
                            f"{index}.{suffix}",
                            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                            384,
                            dir_fd=logs,
                        )
                    )
                timed = ["/usr/bin/time", "-v", "-o", f"/proc/self/fd/{handles[2]}", *argv]
                started = time.monotonic()
                completed = subprocess.run(
                    timed,
                    pass_fds=(fd, venv, socket_fd, build_output_fd, report_output_fd, *handles),
                    stdout=handles[0],
                    stderr=handles[1],
                    check=False,
                )
                elapsed = time.monotonic() - started
            finally:
                for handle in handles:
                    os.close(handle)
            resources = safe.read_at(logs, f"{index}.resources").decode()
            match = re.search("Maximum resident set size \\(kbytes\\): (\\d+)", resources)
            lines = safe.read_at(logs, f"{index}.stdout").decode(errors="replace").splitlines()
            child_resources = [
                json.loads(line.removeprefix("REBUILD_RESOURCE "))
                for line in lines
                if line.startswith("REBUILD_RESOURCE ")
            ]
            result["commands"].append(
                {
                    "module": command[0],
                    "arguments": command[1:],
                    "explicit_database": name,
                    "exit_code": completed.returncode,
                    "elapsed_seconds": elapsed,
                    "wrapper_peak_rss_kib": int(match[1]) if match else None,
                    "python_process_resources": child_resources[-1]
                    if len(child_resources) == 1
                    else None,
                    "private_logs": f"logs/{index}.*",
                }
            )
            safe.write_at(
                fd, f"progress-{index}.json", (json.dumps(result, indent=2) + "\n").encode()
            )
            if completed.returncode:
                raise RuntimeError(
                    f"Isolated DB stage {index} failed; see the private rebuild logs for details"
                )
        candidate = readonly_fingerprint(name, snapshots)
        after = readonly_fingerprint("fl_house_dev", snapshots)
        result["candidate"] = candidate
        result["accepted_after"] = after
        result["baseline_unchanged"] = after == before
        result["mismatching_tables"] = [
            t for t in TABLES if candidate["tables"][t] != before["tables"][t]
        ]
        result.update(compare_schema(candidate["schema"], before["schema"]))
        result["schema_matches"] = result["exact_schema_matches"]
        result["schema_comparison_authority"] = (
            "Compared against the current database; the missing registry table counts as a real "
            "difference"
        )
        reference_ok = False
        if schema_reference is not None:
            expected_files = schema_reference["source_files"]
            if any(
                safe.digest((project / path).read_bytes()) != digest
                for path, digest in expected_files.items()
            ):
                raise RuntimeError("Schema reference source identity changed")
            if (
                schema_reference.get("status") != "passed"
                or schema_reference.get("old_migration_twice_equals_fresh") is not True
            ):
                raise ValueError("Reference schema has not passed its migration checks")
            result["new_structural_reference"] = schema_reference
            result["new_reference_comparison"] = compare_schema(
                candidate["schema"], schema_reference["schema"]
            )
            with psycopg.connect(dsn(name)) as conn:
                conn.read_only = True
                result["candidate_county_registry"] = registry_state(conn)
            reference_ok = result["new_reference_comparison"][
                "structural_schema_matches"
            ] and result["candidate_county_registry"] == {
                "present": True,
                "rows": [["duval", "12031", 26], ["leon", "12073", 47]],
            }
            result["new_structural_reference_matches"] = reference_ok
            result["schema_comparison_authority"] = (
                "The comparison with the current database is kept; the new registry table was "
                "tested against a reference schema built from the recorded migration and from a "
                "fresh install. The current database was not migrated."
            )
        with psycopg.connect(dsn(name)) as conn:
            conn.read_only = True
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT pg_database_size(current_database()),(SELECT count(*) FROM "
                    "product_active),(SELECT count(*) FROM product_release)"
                )
                size, active, releases = cur.fetchone()
                result.update(
                    database_bytes=size, active_release_rows=active, prepared_release_rows=releases
                )
        with safe.directory(project.parent) as repo:
            result["original_input_hashes_unchanged"] = all(
                hash_at(repo, e["path"]) == (e["sha256"], e["bytes"]) for e in plan["files"]
            )
        result["original_data_build_after"] = build_output_identity(project)
        result["original_tier_report_after"] = tier_report_identity(project)
        result["original_tier_report_unchanged"] = (
            result["original_tier_report_after"] == original_tier_report
        )
        result["original_data_build_unchanged"] = (
            result["original_data_build_after"] == original_build_outputs
        )
        result["staged_input_hashes_unchanged"] = all(
            hash_at(fd, e["path"]) == (e["sha256"], e["bytes"]) for e in plan["files"]
        )
        with safe.directory(destination.parent) as parent:
            observed = os.stat(destination.name, dir_fd=parent, follow_symlinks=False)
            anchored = os.fstat(fd)
            if not stat.S_ISDIR(observed.st_mode) or (observed.st_dev, observed.st_ino) != (
                anchored.st_dev,
                anchored.st_ino,
            ):
                raise RuntimeError("Output folder changed during the run; existing files were kept")
        if not (
            result["baseline_unchanged"]
            and (not result["mismatching_tables"])
            and (result["structural_schema_matches"] or reference_ok)
            and result["original_input_hashes_unchanged"]
            and result["staged_input_hashes_unchanged"]
            and result["original_data_build_unchanged"]
            and result["original_tier_report_unchanged"]
            and (active == 0)
            and (releases == 0)
        ):
            raise RuntimeError(
                "Rebuild comparison or row-count check failed; the existing database was not "
                "changed"
            )
        result["status"] = "passed"
    except Exception as exc:
        result["error_type"] = type(exc).__name__
        result["error"] = (
            str(exc)
            if isinstance(exc, (ValueError, RuntimeError))
            else "Run failed; see the private rebuild logs. Nothing was retried or dropped."
        )
        raise
    finally:
        result["finished_at"] = datetime.now(timezone.utc).isoformat()
        result["input_copy_bytes"] = sum(e["bytes"] for e in plan["files"])
        safe.write_at(
            fd, "database-rebuild-receipt.json", (json.dumps(result, indent=2) + "\n").encode()
        )
        for handle in (logs, venv, socket_fd, build_output_fd, report_output_fd):
            if handle is not None:
                os.close(handle)
        os.close(fd)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--database-name", required=True)
    args = parser.parse_args()
    result = run(PROJECT, args.destination, args.database_name)
    print(
        json.dumps(
            {
                "status": result["status"],
                "database": result["database"],
                "receipt": str(args.destination / "database-rebuild-receipt.json"),
            }
        )
    )
