"""Copy just the assigned account from a locally supplied GitCode debug archive."""
import argparse
import os
from pathlib import Path
import re
import tarfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("archive", type=Path)
parser.add_argument("--account", required=True)
parser.add_argument("--directory", type=Path, required=True)
parser.add_argument("--archive-root", default="gitcode-910b4-debug-kit")
args = parser.parse_args()
if not re.fullmatch(r"[A-Za-z0-9_.-]+", args.account) or args.account in {".", ".."}:
    parser.error("Invalid account name")
if not re.fullmatch(r"[A-Za-z0-9_-]+", args.archive_root):
    parser.error("Invalid archive root")
names = [f"{args.account}.{suffix}" for suffix in ("oauth", "refresh", "cookies")]
args.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
if any((args.directory / name).exists() or (args.directory / name).is_symlink() for name in names):
    parser.error("Credential files already exist. Use the existing files or a fresh private directory.")

with tarfile.open(args.archive, "r:gz") as archive:
    contents = {}
    for name in names:
        member = archive.getmember(f"{args.archive_root}/accounts/{name}")
        if not member.isfile() or member.size > 65536:
            parser.error(f"Invalid credential file {name}")
        contents[name] = archive.extractfile(member).read()
for name, data in contents.items():
    path = args.directory / name
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as output:
        output.write(data)
print("Assigned account imported to private directory")
