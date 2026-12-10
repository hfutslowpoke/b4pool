"""Check REST and WebSocket reachability for a remote Jupyter env.

Example:
  python3 check_ws.py --account <account> --env-file env-<account>.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from jupyter_client_ws import Jupyter  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--account", required=True)
    ap.add_argument("--base", default="")
    ap.add_argument("--env-file", default="")
    args = ap.parse_args()

    base = args.base
    if not base:
        p = args.env_file or f"env-{args.account}.json"
        base = json.load(open(p, encoding="utf-8"))["base_url"]

    print("[proxy configured]", bool(os.environ.get("GITCODE_PROXY") or os.environ.get("HTTPS_PROXY")))
    print("[no_proxy]", os.environ.get("GITCODE_NO_PROXY", "0"))

    j = Jupyter(base, args.account)
    try:
        kids = j.get("/api/kernels")
        print("[rest] OK, kernels:", len(kids))
    except Exception as exc:
        print("[rest] FAIL", type(exc).__name__, getattr(getattr(exc, "response", None), "status_code", ""))
        return 1

    kid = j.start_kernel()
    print("[kernel]", kid)
    try:
        ws = j._connect(kid, uuid.uuid4().hex)
        print("[ws] OK")
        ws.close()
        return 0
    except Exception as exc:
        print("[ws] FAIL", type(exc).__name__)
        print("[hint] REST works but WSS is blocked. Set GITCODE_PROXY to a working HTTP proxy,")
        print("       or run on a host whose network allows wss://aihub-run.gitcode.com.")
        return 2
    finally:
        j.stop_kernel(kid)


if __name__ == "__main__":
    raise SystemExit(main())
