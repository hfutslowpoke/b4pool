"""Refresh GitCode OAuth access tokens from stored refresh tokens.

The web front-end calls POST /uc/api/v1/user/token/refresh with:
  Authorization: Bearer <access_token>
  Content-Type: application/x-www-form-urlencoded
  body: refresh_token=<refresh_token>
"""
from __future__ import annotations

import argparse
import os
import sys

import requests

ACC = os.environ.get(
    "GITCODE_ACCOUNT_DIR", os.path.expanduser("~/.config/gitcode/accounts")
)
URL = "https://web-api.gitcode.com/uc/api/v1/user/token/refresh"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def cookie_header(acct: str) -> str:
    p = os.path.join(ACC, f"{acct}.cookies")
    pairs = []
    with open(p, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                pairs.append(line)
    return "; ".join(pairs)


def refresh(acct: str):
    access = open(os.path.join(ACC, f"{acct}.oauth")).read().strip()
    refresh_tok = open(os.path.join(ACC, f"{acct}.refresh")).read().strip()
    s = requests.Session()
    if os.environ.get("GITCODE_NO_PROXY") == "1":
        s.trust_env = False
    r = s.post(
        URL,
        data={"refresh_token": refresh_tok},
        headers={
            "Authorization": f"Bearer {access}",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": UA,
            "Referer": "https://gitcode.com/",
            "Origin": "https://gitcode.com",
            "Cookie": cookie_header(acct),
        },
        timeout=30,
    )
    print(f"[{acct}] HTTP {r.status_code}")
    if r.status_code != 200:
        return False
    d = r.json()
    new_access = d.get("access_token")
    new_refresh = d.get("refresh_token") or refresh_tok
    if not new_access:
        print("no access_token in response")
        return False
    open(os.path.join(ACC, f"{acct}.oauth"), "w").write(new_access + "\n")
    open(os.path.join(ACC, f"{acct}.refresh"), "w").write(new_refresh + "\n")
    # update cookie jar values
    p = os.path.join(ACC, f"{acct}.cookies")
    lines = open(p, encoding="utf-8").read().splitlines()
    out = []
    for line in lines:
        if line.startswith("GITCODE_ACCESS_TOKEN="):
            out.append("GITCODE_ACCESS_TOKEN=" + new_access)
        elif line.startswith("GITCODE_REFRESH_TOKEN="):
            out.append("GITCODE_REFRESH_TOKEN=" + new_refresh)
        else:
            out.append(line)
    open(p, "w").write("\n".join(out) + "\n")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account", required=True)
    args = parser.parse_args()
    raise SystemExit(0 if refresh(args.account) else 1)
