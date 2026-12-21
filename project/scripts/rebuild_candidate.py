"""Reruns the privacy step and the Census margin-of-error step on copies of the saved inputs, with
no network access (using bubblewrap), and writes everything to a new output folder. It checks
every input against its recorded SHA-256 hash first, then compares the results with the
published data files; other scripts also reuse its safe file reading and writing helpers.
"""

from __future__ import annotations
import argparse
import ast
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

PROJECT = Path(__file__).resolve().parents[1]
SHARED_INPUTS = (
    "project/data/raw/census-2026-09-28/summary_file/tracts_12031_12073/B25070.csv",
    "project/data/raw/census-2026-09-28/vrt/B25070_12.csv.zip",
    "project/data/raw/census-2026-09-28/docs/2020-2024_Variance_Replicate_Table_Documentation.pdf",
)
PROJECT_INPUTS = (
    "analysis/investigation-privacy/build.py",
    "scripts/rebuild_candidate.py",
    "analysis/investigation-atlas/build.py",
    "analysis/investigation-atlas/contract.json",
    "analysis/investigation-atlas/decode.js",
    "analysis/investigation-atlas/snapshot.jsonl.gz",
    "analysis/investigation-atlas/snapshot-manifest.json",
    "analysis/investigation-uncertainty/build.py",
    "pipeline/__init__.py",
    "pipeline/normalize/names.py",
    "pipeline/normalize/classifications.py",
    "dist/flhouse-workspace.json",
)
BASELINES = ("app/data/investigation.json", "app/data/uncertainty.json")
OUTPUT_DIRS = ("project/app/data", "privacy-output")
PRIVATE_BASELINE = "private-input/investigation.before.json"
PRIVACY_OUTPUT = "privacy-output/candidate/investigation.json"
MOUNT = "/tmp/flhouse-rebuild-inputs"


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def parts(relative: str) -> tuple[str, ...]:
    path = Path(relative)
    if path.is_absolute() or not path.parts or any(p in {".", ".."} for p in path.parts):
        raise ValueError("Only contained relative paths are permitted")
    return path.parts


@contextmanager
def directory(path: Path):
    absolute = Path(os.path.abspath(path))
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in absolute.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def read_at(root_fd: int, relative: str) -> bytes:
    sequence = parts(relative)
    fd = os.dup(root_fd)
    try:
        for part in sequence[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        file_fd = os.open(sequence[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(file_fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError("Rebuild inputs must be regular files")
            return stream.read()
    finally:
        os.close(fd)


def mkdir_at(root_fd: int, relative: str) -> int:
    fd = os.dup(root_fd)
    try:
        for part in parts(relative):
            try:
                os.mkdir(part, 448, dir_fd=fd)
            except FileExistsError:
                pass
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def write_at(root_fd: int, relative: str, raw: bytes):
    sequence = parts(relative)
    parent = mkdir_at(root_fd, str(Path(*sequence[:-1]))) if len(sequence) > 1 else os.dup(root_fd)
    try:
        fd = os.open(
            sequence[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 384, dir_fd=parent
        )
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
    finally:
        os.close(parent)


def privacy_contract(raw: bytes) -> tuple[dict, str]:
    values = {}
    for node in ast.parse(raw).body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in {"PINS", "BASELINE_SHA"}:
                    values[target.id] = ast.literal_eval(node.value)
    pins, baseline = (values["PINS"], values["BASELINE_SHA"])
    hashes = [baseline, *pins.values()]
    if not isinstance(pins, dict) or any(
        not isinstance(h, str) or len(h) != 64 or any(c not in "0123456789abcdef" for c in h)
        for h in hashes
    ):
        raise ValueError("Invalid list of recorded privacy source hashes")
    for name in pins:
        parts(name)
    return (pins, baseline)


def source_plan(
    project: Path, baseline: Path, expected_payload: Path | None = None
) -> tuple[dict, dict[str, bytes], dict[str, bytes]]:
    staged, expected, manifest = ({}, {}, [])
    with directory(project) as project_fd, directory(project.parent) as shared_fd:
        for origin, names, prefix in (
            (project_fd, PROJECT_INPUTS, "project/"),
            (shared_fd, SHARED_INPUTS, ""),
        ):
            for name in names:
                raw = read_at(origin, name)
                staged[prefix + name] = raw
                manifest.append(
                    {
                        "source": str((project if prefix else project.parent) / name),
                        "destination": prefix + name,
                        "sha256": digest(raw),
                        "bytes": len(raw),
                    }
                )
        pins, baseline_hash = privacy_contract(
            staged["project/analysis/investigation-privacy/build.py"]
        )
        for name, sha in pins.items():
            raw = staged.get(name)
            if raw is None:
                raw = read_at(shared_fd, name)
                staged[name] = raw
                manifest.append(
                    {
                        "source": str(project.parent / name),
                        "destination": name,
                        "sha256": digest(raw),
                        "bytes": len(raw),
                    }
                )
            if digest(raw) != sha:
                raise ValueError("Privacy source does not match its recorded hash: " + name)
        expected[BASELINES[1]] = read_at(project_fd, BASELINES[1])
    baseline = Path(os.path.abspath(baseline))
    with directory(baseline.parent) as parent:
        raw = read_at(parent, baseline.name)
    if digest(raw) != baseline_hash:
        raise ValueError("Original private file does not match its recorded hash")
    staged[PRIVATE_BASELINE] = raw
    manifest.append(
        {
            "source": str(baseline),
            "destination": PRIVATE_BASELINE,
            "sha256": digest(raw),
            "bytes": len(raw),
            "private_input_not_for_export": True,
        }
    )
    expected_path = Path(
        os.path.abspath(
            expected_payload if expected_payload is not None else project / BASELINES[0]
        )
    )
    with directory(expected_path.parent) as parent:
        expected[BASELINES[0]] = read_at(parent, expected_path.name)
    return (
        {
            "scope": "Rebuilds the public data from the saved capture, the full protected-record "
            "lists and the original private file; rebuilds the corrected margins of error "
            "from the saved Census inputs",
            "route": "retained-protection-union-v1",
            "expected_payload": str(expected_path),
            "expected_payload_authority": "File to compare against; a match does not publish it",
            "inputs": manifest,
            "baselines": {
                p: {"sha256": digest(raw), "bytes": len(raw)} for p, raw in expected.items()
            },
            "not_established": [
                "Raw-source database rebuild",
                "New downloads or package installs",
                "A rebuild by someone outside the team",
            ],
        },
        staged,
        expected,
    )


RECORD_FIELDS = {"transform_sha256", "privacy_transform_sha256", "builder_sha256", "generated_at"}


def without_record_fields(value):
    if isinstance(value, dict):
        return {
            key: [
                {k: v for k, v in item.items() if k != "path"} if isinstance(item, dict) else item
                for item in inner
            ]
            if key == "sources" and isinstance(inner, list)
            else without_record_fields(inner)
            for key, inner in value.items()
            if key not in RECORD_FIELDS
        }
    if isinstance(value, list):
        return [without_record_fields(item) for item in value]
    return value


def compare_outputs(actual: dict[str, bytes], expected: dict[str, bytes]) -> dict:
    result = {}
    for name, label in zip(BASELINES, ("investigation", "uncertainty")):
        if without_record_fields(json.loads(actual[name])) != without_record_fields(
            json.loads(expected[name])
        ):
            raise ValueError(f"{label} data differs from the published file")
        result[label] = {
            "data_identical": True,
            "byte_identical": actual[name] == expected[name],
            "set_aside": sorted(RECORD_FIELDS) + ["sources[].path"],
            "sha256": digest(actual[name]),
            "published_sha256": digest(expected[name]),
        }
    return result


def sandbox_command(root_fd: int, writable_fds: list[int], command: list[str]) -> list[str]:
    executable = shutil.which("bwrap")
    if not executable:
        raise RuntimeError("bubblewrap is required; the rebuild will not run without it")
    argv = [
        executable,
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
        MOUNT,
        "--ro-bind",
        f"/proc/self/fd/{root_fd}",
        MOUNT,
    ]
    for fd, name in zip(writable_fds, OUTPUT_DIRS, strict=True):
        argv += ["--bind", f"/proc/self/fd/{fd}", f"{MOUNT}/{name}"]
    return argv + [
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
        "--chdir",
        f"{MOUNT}/project",
        "--",
        "/usr/bin/python3",
        "-I",
        "-B",
        *command,
    ]


def rebuild(
    project: Path,
    destination: Path,
    *,
    baseline: Path,
    expected_payload: Path | None = None,
    dry_run=False,
) -> dict:
    project, destination = (Path(os.path.abspath(project)), Path(os.path.abspath(destination)))
    if destination == project or project in destination.parents:
        raise ValueError("Output must be outside the source project")
    plan, staged, expected = source_plan(project, baseline, expected_payload)
    with directory(destination.parent) as parent:
        try:
            os.stat(destination.name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError(
                "Output folder must be new; existing folders are not overwritten or resumed"
            )
        if dry_run:
            return {**plan, "dry_run": True, "destination": str(destination)}
        os.mkdir(destination.name, 448, dir_fd=parent)
        fd = os.open(destination.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    writable = []
    result = {
        **plan,
        "destination": str(destination),
        "started_at": datetime.now(timezone.utc).isoformat(),
        "python": sys.version,
        "commands": [],
        "status": "failed",
        "network": "Disabled by bubblewrap namespace",
        "filesystem": "Inputs are read-only copies; only the output folder and the build log "
        "folder are writable",
    }
    try:
        for name, raw in staged.items():
            write_at(fd, name, raw)
        for name in OUTPUT_DIRS:
            writable.append(mkdir_at(fd, name))
        commands = [
            [
                "analysis/investigation-privacy/build.py",
                "--baseline",
                f"{MOUNT}/{PRIVATE_BASELINE}",
                "--destination",
                f"{MOUNT}/privacy-output/candidate",
            ],
            ["analysis/investigation-uncertainty/build.py"],
        ]
        for index, command in enumerate(commands):
            argv = sandbox_command(fd, writable, command)
            completed = subprocess.run(
                argv, pass_fds=(fd, *writable), capture_output=True, check=False
            )
            write_at(fd, f"logs/{index}.stdout", completed.stdout)
            write_at(fd, f"logs/{index}.stderr", completed.stderr)
            result["commands"].append(
                {
                    "command": ["/usr/bin/python3", "-I", "-B", *command],
                    "exit_code": completed.returncode,
                    "stdout": f"logs/{index}.stdout",
                    "stderr": f"logs/{index}.stderr",
                }
            )
            if completed.returncode:
                raise RuntimeError(
                    f"Isolated command {index} failed; see the saved logs for details"
                )
        result["comparison"] = compare_outputs(
            {
                BASELINES[0]: read_at(fd, PRIVACY_OUTPUT),
                BASELINES[1]: read_at(fd, "project/" + BASELINES[1]),
            },
            expected,
        )
        result["privacy_transform_receipt"] = json.loads(
            read_at(fd, "privacy-output/candidate/receipt.json")
        )
        if any(read_at(fd, name) != raw for name, raw in staged.items()):
            raise RuntimeError("Staged source/input bytes changed")
        after, _, after_expected = source_plan(project, baseline, expected_payload)
        if after != plan or after_expected != expected:
            raise RuntimeError("Original source/input/baseline identity changed during the rebuild")
        with directory(destination.parent) as checked_parent:
            current = os.stat(destination.name, dir_fd=checked_parent, follow_symlinks=False)
            anchored = os.fstat(fd)
            if not stat.S_ISDIR(current.st_mode) or (current.st_dev, current.st_ino) != (
                anchored.st_dev,
                anchored.st_ino,
            ):
                raise RuntimeError("Output folder changed during the run; existing files were kept")
        result.update(
            status="passed", original_bytes_unchanged=True, staged_input_bytes_unchanged=True
        )
    except Exception as exc:
        result["error"] = str(exc)
        raise
    finally:
        result["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_at(fd, "rebuild-receipt.json", (json.dumps(result, indent=2) + "\n").encode())
        for child in writable:
            os.close(child)
        os.close(fd)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=PROJECT)
    parser.add_argument(
        "--destination",
        type=Path,
        required=True,
        help="New directory outside the project; parent must already exist",
    )
    parser.add_argument(
        "--baseline",
        type=Path,
        required=True,
        help="The original private payload; its hash must match the one recorded for the privacy "
        "step",
    )
    parser.add_argument(
        "--expected-payload",
        type=Path,
        help="File to compare against; defaults to the current app data",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Hash/validate required inputs and plan only; no writes or commands",
    )
    args = parser.parse_args()
    result = rebuild(
        args.project,
        args.destination,
        baseline=args.baseline,
        expected_payload=args.expected_payload,
        dry_run=args.dry_run,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
