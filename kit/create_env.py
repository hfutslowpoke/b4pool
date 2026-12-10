"""Create a 10h NPU notebook container on GitCode aihub.

Example:
  python3 create_env.py --account <account> \
      --path tutorials/CANNBot/01_basics \
      --scan-file tutorials/CANNBot/01_basics/01.01_cannbot_basics.ipynb \
      --ttl 600
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from urllib.parse import quote

import requests

ACC = os.environ.get(
    "GITCODE_ACCOUNT_DIR", os.path.expanduser("~/.config/gitcode/accounts")
)
BASE = "https://web-api.gitcode.com"
DEFAULT_REPO = "https://gitcode.com/cann/cann-learning-hub.git"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def token(account: str) -> str:
    return open(os.path.join(ACC, f"{account}.oauth"), encoding="utf-8").read().strip()


def cookie_header(account: str) -> str:
    p = os.path.join(ACC, f"{account}.cookies")
    pairs = []
    with open(p, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                pairs.append(line)
    return "; ".join(pairs)


def headers(account: str) -> dict:
    # web-api.gitcode.com sits behind a Huawei WAF: the Bearer token alone is
    # not enough, the browser session cookies (HWWAFSESID/HWWAFSESTIME) must
    # be sent as well.
    return {
        "Authorization": f"Bearer {token(account)}",
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Origin": "https://gitcode.com",
        "Referer": "https://gitcode.com/",
        "Cookie": cookie_header(account),
    }


def session() -> requests.Session:
    s = requests.Session()
    if os.environ.get("GITCODE_NO_PROXY") == "1":
        s.trust_env = False
    return s


def insert(account: str, repo: str, path: str, scan: str, ttl: int, disk: str, calc: int, npu: int):
    url = (
        f"{BASE}/aihub/api/v1/notebookcann/insert"
        f"?repoUrl={quote(repo, safe='')}"
        f"&ttl={ttl}&diskSize={quote(disk, safe='')}"
        f"&calculationType={calc}&npuCnt={npu}"
        f"&path={quote(path, safe='')}"
    )
    if scan:
        url += f"&scanFilePath={quote(scan, safe='')}"
    r = session().get(url, headers=headers(account), timeout=60)
    r.raise_for_status()
    return r.json()


def wait_ready(account: str, nb: str, timeout: float = 600) -> dict:
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        last = session().get(
            f"{BASE}/aihub/api/v1/notebookcann/status?notebook_id={nb}",
            headers=headers(account),
            timeout=30,
        ).json()
        if last.get("status") == 1:
            return last
        time.sleep(2)
    return last


def base_from_url(url: str) -> str:
    """Normalise the JupyterLab URL to the Jupyter base URL."""
    if "/lab/tree/" in url:
        return url.split("/lab/tree/")[0]
    if url.endswith("/lab"):
        return url[:-4]
    if "/lab" in url:
        return url.split("/lab", 1)[0]
    return url.rstrip("/")


def access_url(account: str, nb: str) -> str:
    r = session().get(
        f"{BASE}/aihub/api/v1/notebookcann/notebookcann/{nb}",
        headers=headers(account),
        timeout=60,
    )
    r.raise_for_status()
    return r.text.strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--account", required=True)
    ap.add_argument("--path", required=True, help="repo subdirectory to materialise")
    ap.add_argument("--scan-file", default="", help="optional notebook to register/open")
    ap.add_argument("--repo", default=DEFAULT_REPO)
    ap.add_argument("--ttl", type=int, default=600, help="minutes, max 600")
    ap.add_argument("--disk", default="40Gi")
    ap.add_argument("--calc-type", type=int, default=1, help="1=NPU, 2=GPU, 3=CPU")
    ap.add_argument("--npu-cnt", type=int, default=1, choices=[1, 2])
    ap.add_argument("--no-wait", action="store_true")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    resp = insert(
        args.account, args.repo, args.path, args.scan_file,
        args.ttl, args.disk, args.calc_type, args.npu_cnt,
    )
    nb = resp.get("notebook_id")
    if not nb:
        print(json.dumps(resp, ensure_ascii=False, indent=2))
        return 1

    if not args.no_wait:
        wait_ready(args.account, nb)

    url = access_url(args.account, nb)
    base = base_from_url(url)
    rec = {
        "account": args.account,
        "notebook_id": nb,
        "base_url": base,
        "lab_url": url,
        "path": args.path,
        "scan_file": args.scan_file,
        "ttl_minutes": args.ttl,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    out = args.out or f"env-{args.account}.json"
    json.dump(rec, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps(rec, ensure_ascii=False, indent=2))
    print(f"\n[saved] {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
