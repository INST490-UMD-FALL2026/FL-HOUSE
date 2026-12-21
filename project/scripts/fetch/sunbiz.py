"""Downloads Florida Division of Corporations (Sunbiz) company files over SFTP: the quarterly
corporation files (cordata.zip and corevent.zip) or the daily filing and event files for a date
range. It reads the public password from the Sunbiz data downloads page and checks the server's
host keys against saved fingerprints before connecting.
"""

from __future__ import annotations
import argparse
import html
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import log_entry, new_run_dir, now_et, sha256_file

HOST = "sftp.floridados.gov"
USER = "Public"
PASSWORD_PAGE = "https://dos.fl.gov/sunbiz/other-services/data-downloads/"
USER_AGENT = "FL-HOUSE-fetch/1.0 (Python-urllib)"
KNOWN_HOSTS = Path(__file__).resolve().parent / "sunbiz_known_hosts"
PINNED_FINGERPRINTS = {
    "ED25519": "SHA256:xTpc6X81is5Nyh2QXR6hIRhS7ayx5/BMr162zB73xyQ",
    "RSA": "SHA256:Uv7WZDtGBkIOE4QMpvdJp4h46Dx3/idG/jHfiE5bEJA",
    "ECDSA": "SHA256:TPtpEBn4t/fjdWpecrIQ0BgLXRAqj9wjDkoCNIggZEE",
}
QUARTERLY_DIR = "doc/Quarterly/Cor"
QUARTERLY_FILES = ["cordata.zip", "corevent.zip"]
LIST_DIRS = [QUARTERLY_DIR, "doc/Quarterly/Non-Profit", "doc/cor", "doc/cor/events"]
LS_LINE = re.compile(
    "^([d\\-l][rwx\\-]{9})\\s+\\d+\\s+\\S+\\s+\\S+\\s+(\\d+)\\s+(\\w{3}\\s+\\d{1,2}\\s+[\\d:]{4,5})\\s+(.+)$"
)


def public_password() -> str:
    request = urllib.request.Request(
        PASSWORD_PAGE, headers={"User-Agent": USER_AGENT, "Accept": "text/html"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        page = response.read().decode("utf-8", "replace")
    text = html.unescape(re.sub("<[^>]+>", " ", page))
    match = re.search("Password\\s*[:=]\\s*(\\S+)", text)
    if not match:
        sys.exit(f"The public password was not found on {PASSWORD_PAGE}; open the page and check it.")
    return match.group(1)


def fingerprints(known_hosts_text: str) -> dict:
    with tempfile.NamedTemporaryFile("w", suffix=".known_hosts", delete=False) as handle:
        handle.write(known_hosts_text)
        path = handle.name
    try:
        out = subprocess.run(
            ["ssh-keygen", "-lf", path], capture_output=True, text=True, check=True
        ).stdout
    finally:
        os.unlink(path)
    found = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 4:
            found[parts[-1].strip("()")] = parts[1]
    return found


def verify_host_keys() -> dict:
    tracked = fingerprints(KNOWN_HOSTS.read_text())
    if tracked != PINNED_FINGERPRINTS:
        sys.exit(f"{KNOWN_HOSTS.name} does not match PINNED_FINGERPRINTS: {tracked}")
    scan = subprocess.run(
        ["ssh-keyscan", "-T", "20", "-t", "ed25519,rsa,ecdsa", HOST], capture_output=True, text=True
    )
    live = fingerprints(scan.stdout)
    if not live:
        sys.exit(f"ssh-keyscan returned no keys for {HOST}: {scan.stderr.strip()}")
    for key_type, fp in live.items():
        if PINNED_FINGERPRINTS.get(key_type) != fp:
            sys.exit(
                f"HOST KEY MISMATCH for {HOST} {key_type}: live {fp}, pinned {PINNED_FINGERPRINTS.get(key_type)}. Stopping; confirm the new key independently."
            )
    return live


class Sftp:
    def __init__(self, password: str):
        self._tmp = tempfile.mkdtemp(prefix="sunbiz-askpass-")
        self._askpass = Path(self._tmp) / "askpass.sh"
        self._askpass.write_text("#!/bin/sh\nprintf '%s\\n' \"$SUNBIZ_SFTP_PASSWORD\"\n")
        self._askpass.chmod(stat.S_IRWXU)
        self._env = dict(
            os.environ,
            SUNBIZ_SFTP_PASSWORD=password,
            SSH_ASKPASS=str(self._askpass),
            SSH_ASKPASS_REQUIRE="force",
            DISPLAY=os.environ.get("DISPLAY", ":0"),
        )
        self._password = password

    def run(self, commands: list[str], timeout: int = 3600) -> tuple[int, str, str]:
        cmd = [
            "sftp",
            "-q",
            "-o",
            f"UserKnownHostsFile={KNOWN_HOSTS}",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "PubkeyAuthentication=no",
            "-o",
            "PreferredAuthentications=password,keyboard-interactive",
            "-o",
            "NumberOfPasswordPrompts=1",
            "-o",
            "ConnectTimeout=30",
            f"{USER}@{HOST}",
        ]
        proc = subprocess.run(
            cmd,
            input="\n".join(commands) + "\n",
            capture_output=True,
            text=True,
            env=self._env,
            timeout=timeout,
        )
        out, err = (proc.stdout, proc.stderr)
        if self._password in out or self._password in err:
            out, err = (
                out.replace(self._password, "[REDACTED]"),
                err.replace(self._password, "[REDACTED]"),
            )
        return (proc.returncode, out, err)

    def close(self) -> None:
        shutil.rmtree(self._tmp, ignore_errors=True)


def quote(path: str) -> str:
    return f'"{path}"' if " " in path else path


def parse_listing(text: str) -> list[dict]:
    rows, current = ([], None)
    for line in text.splitlines():
        m = re.match('^sftp> ls -l "?(.*?)"?$', line)
        if m:
            current = m.group(1)
            continue
        if line.startswith("sftp>"):
            current = None
            continue
        m = LS_LINE.match(line)
        if m and current:
            name = m.group(4).rstrip("/")
            rows.append(
                {
                    "directory": current,
                    "name": name,
                    "is_dir": m.group(1).startswith("d"),
                    "size": int(m.group(2)),
                    "listed_mtime": re.sub("\\s+", " ", m.group(3)),
                }
            )
    return rows


def file_date(name: str) -> tuple[date | None, str | None]:
    m = re.match("^(\\d{4})(\\d{2})(\\d{2})(c|ce)\\.txt$", name, re.I)
    if m:
        y, mo, d, k = (int(m[1]), int(m[2]), int(m[3]), m[4].lower())
    else:
        m = re.match("^(\\d{2})(\\d{2})(\\d{2})(c|ce)\\.dat$", name, re.I)
        if not m:
            return (None, None)
        yy = int(m[3])
        y, mo, d, k = (1900 + yy if yy > 50 else 2000 + yy, int(m[1]), int(m[2]), m[4].lower())
    try:
        return (date(y, mo, d), "filings" if k == "c" else "events")
    except ValueError:
        return (None, None)


def listing(sftp: Sftp, dirs: list[str], run: Path | None, tag: str) -> list[dict]:
    start = now_et()
    rc, out, err = sftp.run([f"ls -l {quote(d)}" for d in dirs])
    rows = parse_listing(out)
    if run:
        (run / "results" / f"sftp-listing-{tag}.txt").write_text(
            f"{start}\n{out}\n{err}", encoding="utf-8"
        )
        (run / "results" / f"sftp-listing-{tag}.json").write_text(
            json.dumps(rows, indent=1), encoding="utf-8"
        )
        log_entry(
            run,
            {
                "key": f"listing:{tag}",
                "url": f"sftp://{HOST}/{USER}/ ls -l " + "; ".join(dirs),
                "local_file": f"results/sftp-listing-{tag}.txt",
                "retrieved_start_et": start,
                "retrieved_end_et": now_et(),
                "http_status": None,
                "last_modified": None,
                "content_type": None,
                "content_length_header": None,
                "bytes": None,
                "sha256": None,
                "entries": len(rows),
                "sftp_returncode": rc,
                "error": None if rc == 0 else err.strip()[-500:],
            },
        )
    if rc != 0 and (not rows):
        sys.exit(f"sftp listing failed (rc={rc}): {err.strip()[-500:]}")
    return rows


def get_file(sftp: Sftp, run: Path, remote_dir: str, entry: dict, subdir: str) -> dict:
    remote = f"{remote_dir}/{entry['name']}"
    dest = run / "raw" / subdir / entry["name"]
    if dest.exists():
        raise FileExistsError(f"Refusing to overwrite existing file: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    start = now_et()
    rc, out, err = sftp.run([f"get {quote(remote)} {quote(str(dest))}"])
    rec = {
        "key": f"{subdir}:{entry['name']}",
        "url": f"sftp://{HOST}/{USER}/{remote}",
        "local_file": str(dest.relative_to(run)),
        "retrieved_start_et": start,
        "retrieved_end_et": now_et(),
        "http_status": None,
        "last_modified": f"{entry['listed_mtime']} (server listing; time zone not stated)",
        "content_type": None,
        "content_length_header": None,
        "listed_size": entry["size"],
        "sftp_returncode": rc,
        "error": None,
    }
    if dest.exists():
        rec.update(bytes=dest.stat().st_size, sha256=sha256_file(dest))
        if rec["bytes"] != entry["size"]:
            rec["error"] = f"size {rec['bytes']} differs from listed {entry['size']}"
    else:
        rec.update(bytes=None, sha256=None, error=(err.strip() or out.strip())[-500:] or f"rc={rc}")
    log_entry(run, rec)
    print(
        f"{('OK ' if not rec['error'] else 'ERR')} {remote} {rec.get('bytes')} bytes {rec.get('sha256') or rec['error']}"
    )
    return rec


def daily_dirs(start: date, end: date, kind: str) -> list[str]:
    bases = {
        "filings": ["doc/cor"],
        "events": ["doc/cor/events"],
        "both": ["doc/cor", "doc/cor/events"],
    }[kind]
    dirs = []
    for base in bases:
        dirs.append(base)
        for year in range(start.year, end.year + 1):
            dirs.append(f"{base}/{year}")
        if start.year < 2011:
            dirs.append(f"{base}/Prior to 2011")
    return dirs


def freeze_code(run: Path) -> None:
    here = Path(__file__).resolve().parent
    for name in ("sunbiz.py", "_common.py", "sunbiz_known_hosts"):
        target = run / "scripts" / name
        if not target.exists():
            shutil.copy2(here / name, target)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--list", action="store_true", help="list quarterly and top-level daily directories"
    )
    parser.add_argument("--get", choices=["quarterly", "daily"])
    parser.add_argument("--from", dest="date_from", help="first filing date, YYYY-MM-DD (daily)")
    parser.add_argument("--to", dest="date_to", help="last filing date, YYYY-MM-DD (daily)")
    parser.add_argument(
        "--kind",
        choices=["filings", "events", "both"],
        default="both",
        help="daily files: yyyymmddc (filings), yyyymmddce (events), or both",
    )
    parser.add_argument("--slug", help="run folder slug; required for --get (default sunbiz-fetch)")
    parser.add_argument("--run-date", help="override the run folder date (default today)")
    args = parser.parse_args()
    if not args.list and (not args.get):
        parser.error("choose --list and/or --get")
    if args.get == "daily" and (not (args.date_from and args.date_to)):
        parser.error("--get daily needs --from and --to")
    run = None
    if args.get or args.slug:
        run = new_run_dir(args.slug or "sunbiz-fetch", args.run_date)
        freeze_code(run)
        print(f"run folder: {run}")
    live = verify_host_keys()
    print("host keys match the pins:", ", ".join(f"{k} {v}" for k, v in sorted(live.items())))
    sftp = Sftp(public_password())
    try:
        if args.list:
            rows = listing(sftp, LIST_DIRS, run, "overview")
            for d in LIST_DIRS:
                files = [r for r in rows if r["directory"] == d and (not r["is_dir"])]
                dated = sorted(
                    (file_date(r["name"])[0], r) for r in files if file_date(r["name"])[0]
                )
                print(
                    f"\n{d}: {len(files)} files, {sum(1 for r in rows if r['directory'] == d and r['is_dir'])} folders"
                )
                if d.startswith("doc/Quarterly"):
                    for r in files:
                        print(f"  {r['name']:<20} {r['size']:>14,} bytes  {r['listed_mtime']}")
                elif dated:
                    print(
                        f"  dated files {dated[0][0]} .. {dated[-1][0]}; latest {dated[-1][1]['name']} {dated[-1][1]['size']:,} bytes {dated[-1][1]['listed_mtime']}"
                    )
        if args.get == "quarterly":
            rows = listing(sftp, [QUARTERLY_DIR], run, "quarterly")
            for name in QUARTERLY_FILES:
                entry = next((r for r in rows if r["name"].lower() == name), None)
                if not entry:
                    print(f"ERR {QUARTERLY_DIR}/{name} not in listing")
                    continue
                get_file(sftp, run, QUARTERLY_DIR, entry, "quarterly")
        if args.get == "daily":
            start = datetime.strptime(args.date_from, "%Y-%m-%d").date()
            end = datetime.strptime(args.date_to, "%Y-%m-%d").date()
            if end < start:
                parser.error("--to is before --from")
            dirs = daily_dirs(start, end, args.kind)
            rows = listing(sftp, dirs, run, f"daily-{start}-{end}")
            wanted = []
            for r in rows:
                d, k = file_date(r["name"])
                if (
                    d
                    and start <= d <= end
                    and (not r["is_dir"])
                    and (args.kind == "both" or k == args.kind)
                ):
                    wanted.append((d, k, r))
            if not wanted:
                print("no daily files in that range (weekends and holidays have none)")
            for d, k, r in sorted(wanted, key=lambda x: (x[0], x[1])):
                get_file(sftp, run, r["directory"], r, "daily")
            missing = [start + timedelta(n) for n in range((end - start).days + 1)]
            missing = [
                x for x in missing if x.weekday() < 5 and (not any(w[0] == x for w in wanted))
            ]
            if missing:
                print("weekdays with no file in the listing:", ", ".join(map(str, missing)))
    finally:
        sftp.close()
    if run:
        print(f"\nlog: {run / 'results' / 'download-log.jsonl'}")


if __name__ == "__main__":
    main()
