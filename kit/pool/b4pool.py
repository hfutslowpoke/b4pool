"""Submit and inspect B4 development jobs through an SSH forced command."""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time

TERMINAL = ("done", "failed", "lost")
MAX_UPLOAD = 64 * 1024 * 1024
MAX_UNPACKED = 256 * 1024 * 1024
OWNER = re.compile(r"[a-z][a-z0-9-]{0,15}")
JOB = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
PRIVATE_PARTS = {".git", ".ssh", ".config", "accounts", "__pycache__", ".env"}
PRIVATE_SUFFIXES = (".cookies", ".oauth", ".refresh", ".pem", ".key")


def open_database(root):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    database = sqlite3.connect(root / "jobs.sqlite", timeout=20)
    database.row_factory = sqlite3.Row
    database.execute("PRAGMA journal_mode=WAL")
    database.execute("""CREATE TABLE IF NOT EXISTS jobs (
        owner TEXT NOT NULL, job TEXT NOT NULL, digest TEXT NOT NULL,
        phase TEXT NOT NULL DEFAULT 'queued', queued REAL NOT NULL,
        build_s INTEGER NOT NULL, npu_s INTEGER NOT NULL,
        slot TEXT, generation TEXT, expires REAL, npu_started REAL, npu_elapsed REAL,
        outcome TEXT, note TEXT, updated REAL NOT NULL,
        PRIMARY KEY (owner, job)
    )""")
    return database


def valid_path(path):
    return all(part not in PRIVATE_PARTS and not part.startswith((".env.", "env.private"))
               and not part.endswith(PRIVATE_SUFFIXES) for part in path.parts)


def pack(source):
    if not (source / "run_npu.sh").is_file():
        raise ValueError("staging must contain run_npu.sh")
    buffer = io.BytesIO()
    size = 0
    with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode="w") as archive:
            for path in sorted(source.rglob("*")):
                name = path.relative_to(source)
                if (not valid_path(name) or path.is_symlink()
                        or not (path.is_file() or path.is_dir())):
                    raise ValueError(f"invalid staged path: {name}")
                info = archive.gettarinfo(str(path), name.as_posix())
                size += info.size
                if size > MAX_UNPACKED:
                    raise ValueError("staging exceeds 256 MiB unpacked")
                info.mtime = info.uid = info.gid = 0
                info.uname = info.gname = ""
                if path.is_file():
                    with path.open("rb") as content:
                        archive.addfile(info, content)
                else:
                    archive.addfile(info)
    if buffer.tell() > MAX_UPLOAD:
        raise ValueError("staging exceeds 64 MiB compressed")
    return buffer.getvalue()


def unpack(data, destination):
    total = 0
    seen = set()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for entry in archive:
            path = Path(entry.name)
            total += entry.size
            if (not path.parts or path.is_absolute() or ".." in path.parts
                    or not valid_path(path) or path in seen
                    or not (entry.isfile() or entry.isdir())
                    or entry.size < 0 or total > MAX_UNPACKED):
                raise ValueError("invalid archive entry or unpacked size")
            seen.add(path)
            target = destination / path
            if entry.isdir():
                target.mkdir(mode=0o700, parents=True, exist_ok=True)
            else:
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with archive.extractfile(entry) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)
                target.chmod(0o600 | (entry.mode & 0o100))
    if not (destination / "run_npu.sh").is_file():
        raise ValueError("staging must contain run_npu.sh")


def job_path(root, owner, job):
    return root / "jobs" / owner / job


def add_job(root, database, owner, job, build_s, npu_s, data):
    digest = hashlib.sha256(data).hexdigest()
    target = job_path(root, owner, job)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".intake-") as temp:
        payload = Path(temp) / "payload"
        payload.mkdir()
        unpack(data, payload)
        with database:
            database.execute("BEGIN IMMEDIATE")
            existing = database.execute(
                "SELECT digest FROM jobs WHERE owner=? AND job=?", (owner, job)).fetchone()
            if existing:
                if existing["digest"] != digest:
                    raise ValueError("job ID already used with different staging; choose a new ID")
                return record(database, owner, job)
            target.mkdir(exist_ok=True)
            previous = target / "payload"
            if previous.exists():
                # An earlier intake crashed before committing the row.
                shutil.rmtree(previous)
            payload.rename(previous)
            now = time.time()
            database.execute("""INSERT INTO jobs
                (owner, job, digest, queued, build_s, npu_s, updated)
                VALUES (?, ?, ?, ?, ?, ?, ?)""", (owner, job, digest, now, build_s, npu_s, now))
    return record(database, owner, job)


def public_job(row):
    return {key: row[key] for key in row.keys() if key not in {"generation", "expires"}}


def record(database, owner, job):
    row = database.execute("SELECT * FROM jobs WHERE owner=? AND job=?", (owner, job)).fetchone()
    if row is None:
        raise ValueError("no such job for this environment")
    return public_job(row)


def pool_status(root, database):
    try:
        slots = json.loads((root / "slots-status.json").read_text())
    except FileNotFoundError:
        slots = {"at": None, "slots": []}
    jobs = database.execute("""SELECT * FROM jobs WHERE phase NOT IN ('done','failed','lost')
                              ORDER BY queued""")
    return {**slots, "jobs": [public_job(job) for job in jobs]}


def request(root, owner):
    if not OWNER.fullmatch(owner):
        raise ValueError("invalid environment label")
    source = sys.stdin.buffer
    header = json.loads(source.readline(4096))
    action = header["action"]
    with open_database(root) as database:
        if action == "status":
            print(json.dumps(pool_status(root, database), indent=2))
            return
        job = header["job"]
        if not JOB.fullmatch(job):
            raise ValueError("job ID must be 1–64 lowercase letters, digits or hyphens")
        if action == "submit":
            size = int(header["size"])
            build_s = int(header["build_s"])
            npu_s = int(header["npu_s"])
            if not (0 < size <= MAX_UPLOAD and 0 <= build_s <= 3600 and 1 <= npu_s <= 3600):
                raise ValueError("invalid upload size or stage estimate")
            data = source.read(size)
            if len(data) != size or hashlib.sha256(data).hexdigest() != header["digest"]:
                raise ValueError("truncated archive or SHA256 mismatch")
            result = add_job(root, database, owner, job, build_s, npu_s, data)
        elif action == "job":
            result = record(database, owner, job)
        elif action == "fetch":
            result = record(database, owner, job)
            path = job_path(root, owner, job) / "artifacts.tar.gz"
            if result["phase"] not in TERMINAL or not path.exists():
                raise ValueError("no archived results yet; check job status")
            with path.open("rb") as output:
                shutil.copyfileobj(output, sys.stdout.buffer)
            return
        else:
            raise ValueError("unknown request")
    print(json.dumps(result, indent=2))


def client(args):
    header = {"action": args.command}
    if hasattr(args, "job"):
        header["job"] = args.job
    data = b""
    if args.command == "submit":
        data = pack(args.source)
        header.update(size=len(data), digest=hashlib.sha256(data).hexdigest(),
                      build_s=args.build_sec, npu_s=args.npu_sec)
    payload = json.dumps(header).encode() + b"\n" + data
    if args.local:
        command = [sys.executable, __file__, "--config", str(args.config), "request", args.local]
    else:
        command = ["ssh", "-o", "BatchMode=yes", "-T", "--", args.ssh]
    if args.command == "fetch":
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=args.output.parent, delete=False) as result:
            tmp = Path(result.name)
            try:
                subprocess.run(command, input=payload, stdout=result, check=True)
                result.close()
                os.link(tmp, args.output)
            finally:
                tmp.unlink()
    else:
        subprocess.run(command, input=payload, check=True)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path.home() / ".config/b4pool/default/pool.json")
    transport = parser.add_mutually_exclusive_group()
    transport.add_argument("--ssh", default="b4-pool", help="SSH config alias")
    transport.add_argument("--local", metavar="ENVIRONMENT", help="local coordinator clients only")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve")
    commands.add_parser("status")
    commands.add_parser("request").add_argument("owner")
    commands.add_parser("job").add_argument("job")
    submit = commands.add_parser("submit")
    submit.add_argument("job")
    submit.add_argument("source", type=Path)
    submit.add_argument("--build-sec", type=int, default=60)
    submit.add_argument("--npu-sec", type=int, default=180)
    fetch = commands.add_parser("fetch")
    fetch.add_argument("job")
    fetch.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.command in {"serve", "request"}:
        config = json.loads(args.config.read_text())
        root = Path(config["state_dir"]).expanduser().resolve()
        if args.command == "serve":
            from worker import serve
            serve(root, args.config)
        else:
            request(root, args.owner)
    else:
        client(args)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, sqlite3.Error,
            tarfile.TarError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error))
