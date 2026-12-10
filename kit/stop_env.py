"""Stop a notebook container created by create_env.py.

Examples:
  python3 stop_env.py --account <account>
  python3 stop_env.py --account <account> --notebook-id <id>
"""
from __future__ import annotations

import argparse
import json
import os

import requests

ACC = os.environ.get(
    "GITCODE_ACCOUNT_DIR", os.path.expanduser("~/.config/gitcode/accounts")
)
BASE = "https://web-api.gitcode.com"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def cookie_header(account: str) -> str:
    path = os.path.join(ACC, f"{account}.cookies")
    pairs = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                pairs.append(line)
    return "; ".join(pairs)


def headers(account: str, token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Origin": "https://gitcode.com",
        "Referer": "https://gitcode.com/",
        "Cookie": cookie_header(account),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--account", required=True)
    ap.add_argument("--notebook-id", default="")
    ap.add_argument("--env-file", default="")
    args = ap.parse_args()

    nb = args.notebook_id
    if not nb:
        p = args.env_file or f"env-{args.account}.json"
        if os.path.exists(p):
            nb = json.load(open(p, encoding="utf-8")).get("notebook_id", "")
    if not nb:
        raise SystemExit("provide --notebook-id or create env-<account>.json")

    token = open(os.path.join(ACC, f"{args.account}.oauth"), encoding="utf-8").read().strip()
    s = requests.Session()
    if os.environ.get("GITCODE_NO_PROXY") == "1":
        s.trust_env = False
    r = s.post(
        f"{BASE}/aihub/api/v1/notebookcann/stop?notebookId={nb}",
        headers=headers(args.account, token),
        timeout=60,
    )
    print(r.status_code, r.text[:500])
    return 0 if r.status_code == 200 else 1


if __name__ == "__main__":
    raise SystemExit(main())
