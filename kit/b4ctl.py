"""Transfer and run an isolated development job on an assigned B4 notebook."""
import argparse
import base64
import hashlib
import io
import json
import re
from pathlib import Path
import tarfile
import time
from urllib.parse import quote

import requests

from jupyter_client_ws import Jupyter


KIT = Path(__file__).resolve().parent
STAGES = ("build", "npu", "verify")
JOB_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


def connect(file):
    record = json.loads(file.read_text())
    return Jupyter(record["base_url"], record["account"])


def route(*parts):
    return "/api/contents/" + "/".join(quote(p, safe="") for p in parts)


def execute(client, code, path=None):
    options = {"name": "python3"}
    if path is not None:
        options["path"] = path
    kernel = client.post("/api/kernels", options)["id"]
    try:
        reply = client.execute(kernel, code, timeout=75)
    finally:
        client.stop_kernel(kernel)
    if reply["status"] != "ok":
        raise RuntimeError(reply.get("error") or "Jupyter execution failed or timed out")
    if reply.get("text"):
        print(reply["text"].rstrip())


def bundle(source):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for path in sorted(source.rglob("*")):
            relative = path.relative_to(source)
            if (any(part in {".git", "accounts", "__pycache__"} for part in relative.parts)
                    or path.name == ".env" or path.name.startswith((".env.", "env.private"))
                    or path.suffix in {".cookies", ".oauth", ".refresh", ".pem", ".key"}):
                raise ValueError(f"Remove private or generated content from the staged input: {relative}")
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise ValueError(f"Stage ordinary files and directories only: {relative}")
            archive.add(path, arcname=f"payload/{relative.as_posix()}", recursive=False)
        for name in ("remote_job.py", "npu_lock.sh"):
            archive.add(KIT / name, arcname=name, recursive=False)
    return buffer.getvalue()


def upload(client, folder, source, *, resume=False):
    if not source.is_dir() or not (source / "run_npu.sh").is_file():
        raise ValueError("Provide a staging directory containing run_npu.sh")
    data = bundle(source)
    digest = hashlib.sha256(data).hexdigest()
    try:
        client.get(route(folder), params={"content": 0})
    except requests.HTTPError as error:
        if error.response.status_code != 404:
            raise
        client.put(route(folder), {"type": "directory"})
    else:
        if not resume:
            raise FileExistsError("Job already exists. Use a new job ID.")
        # The pool owns this deterministic folder and has not run a stage yet.
        try:
            client.get(route(folder, "upload.ok"), params={"content": 0})
            return
        except requests.HTTPError as error:
            if error.response.status_code != 404:
                raise
    client.put(route(folder, "bundle.tar.gz"),
               {"type": "file", "format": "base64", "content": base64.b64encode(data).decode("ascii")})
    execute(client, f"""
from pathlib import Path
import hashlib
import tarfile
archive = Path("bundle.tar.gz")
assert hashlib.sha256(archive.read_bytes()).hexdigest() == {digest!r}
with tarfile.open(archive) as source:
    source.extractall(".", filter="data")
Path("upload.ok").write_text({digest!r})
print("Input archive verified", {digest!r}, flush=True)
""", folder)


def start(client, folder, stage):
    # The controller receives an acknowledgement while the stage survives kernel shutdown.
    execute(client, f"""
import subprocess
import sys
subprocess.run([sys.executable, "remote_job.py", "start", {stage!r}], check=True)
print({stage!r}, "queued", flush=True)
""", folder)


def status(client, folder, stage):
    path = route(folder, "artifacts", "stages", stage, "state.json")
    try:
        return json.loads(client.get(path)["content"])
    except requests.HTTPError as error:
        if error.response.status_code != 404:
            raise
        return {"state": "missing"}


def wait(client, folder, stage, timeout):
    deadline = time.monotonic() + timeout
    last_state = None
    while True:
        report = status(client, folder, stage)
        state = report["state"]
        if state != last_state:
            print(stage, state, flush=True)
            last_state = state
        if state == "done":
            return
        if state in {"failed", "missing"}:
            raise RuntimeError(f"{stage} {state}. Use status or collect for details.")
        if time.monotonic() >= deadline:
            raise TimeoutError("Wait expired. The remote stage continues. Use status or wait.")
        time.sleep(3)


def collect(client, parts, destination):
    destination.mkdir(parents=True, exist_ok=True)
    listing = client.get(route(*parts))["content"]
    for entry in listing:
        name = entry["name"]
        if name != Path(name).name or name in {".", ".."}:
            raise ValueError("Unexpected artifact name")
        path = destination / name
        if entry["type"] == "directory":
            collect(client, (*parts, name), path)
        elif entry["type"] == "file":
            result = client.get(route(*parts, name), params={"format": "base64"})
            data = base64.b64decode(result["content"])
            path.write_bytes(data)


def parse():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", required=True, type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("info")
    for name in ("upload", "start", "run", "status", "wait", "collect"):
        command = commands.add_parser(name)
        command.add_argument("job")
        if name == "upload":
            command.add_argument("source", type=Path)
        if name in {"start", "run", "status", "wait"}:
            command.add_argument("stage", choices=STAGES)
        if name in {"run", "wait"}:
            command.add_argument("--timeout", type=float, default=7200)
        if name == "collect":
            command.add_argument("destination", type=Path)
    args = parser.parse_args()
    if args.command != "info" and not JOB_ID.fullmatch(args.job):
        parser.error("job must be 1–64 lowercase ASCII letters, digits or hyphens")
    return args


def main():
    args = parse()
    client = connect(args.env)
    if args.command == "info":
        execute(client, """
import os
import shutil
import subprocess
for name in ("bisheng", "cmake", "msprof", "flock"):
    print(name, shutil.which(name), flush=True)
print("ASCEND_HOME_PATH", os.environ.get("ASCEND_HOME_PATH"), flush=True)
subprocess.run(["npu-smi", "info"], check=True)
""")
        return
    folder = "b4pool-" + args.job
    if args.command == "upload":
        upload(client, folder, args.source.resolve())
    elif args.command == "collect":
        collect(client, (folder, "artifacts"), args.destination)
    elif args.command == "status":
        print(json.dumps(status(client, folder, args.stage), indent=2))
    else:
        if args.command in {"start", "run"}:
            start(client, folder, args.stage)
        if args.command in {"run", "wait"}:
            wait(client, folder, args.stage, args.timeout)


if __name__ == "__main__":
    try:
        main()
    except (OSError, TimeoutError, requests.RequestException, RuntimeError, ValueError) as error:
        raise SystemExit(str(error))
