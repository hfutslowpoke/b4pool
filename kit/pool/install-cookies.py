"""Install GitCode cookie files from a decrypted tar stream on the coordinator."""
import argparse
import io
import os
import re
from pathlib import Path
import sys
import tarfile

def credentials(stream, expect_count):
    data = stream.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        raise ValueError("Cookie archive exceeds 1 MiB")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        members = archive.getmembers()
        names = {member.name for member in members}
        if not names or len(names) != len(members):
            raise ValueError("Cookie archive must have unique members")
        if expect_count is not None and len(members) != expect_count:
            raise ValueError("Cookie archive has an unexpected member count")
        if any(not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*\.cookies", name) for name in names):
            raise ValueError("Cookie archive member must be an account .cookies file")
        for member in members:
            if not member.isfile() or not 0 < member.size <= 65536:
                raise ValueError("Unexpected cookie file")
            cookie = archive.extractfile(member).read()
            pairs = dict(line.strip().split("=", 1)
                         for line in cookie.decode("utf-8").splitlines()
                         if "=" in line and not line.lstrip().startswith("#"))
            oauth, refresh = (pairs.get(key, "").strip() for key in
                              ("GITCODE_ACCESS_TOKEN", "GITCODE_REFRESH_TOKEN"))
            if not oauth or not refresh:
                raise ValueError("Cookie file lacks a usable access/refresh token pair")
            yield member.name, cookie
            yield member.name.removesuffix(".cookies") + ".oauth", (oauth + "\n").encode()
            yield member.name.removesuffix(".cookies") + ".refresh", (refresh + "\n").encode()


def install(folder, data):
    os.umask(0o077)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder.chmod(0o700)
    for name, contents in data.items():
        path = folder / name
        if path.is_symlink() or (path.exists() and (not path.is_file() or path.read_bytes() != contents)):
            raise ValueError(f"Existing credential differs for {name}; use a fresh private directory")
    for name, contents in data.items():
        path = folder / name
        if not path.exists():
            with path.open("xb") as handle:
                handle.write(contents)
        path.chmod(0o600)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--expect-count", type=int)
    args = parser.parse_args()
    try:
        install(args.directory.expanduser(), dict(credentials(sys.stdin.buffer, args.expect_count)))
    except (OSError, ValueError, tarfile.TarError) as exc:
        parser.exit(1, f"{exc}\n")
    print("Installed cookie credentials into the coordinator's private directory")
