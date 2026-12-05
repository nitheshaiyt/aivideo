#!/usr/bin/env python3
"""Operations: python ops.py health | stats | maintain | approvals | approve <id> [--at ISO] | reject <id> |
   slot [--mode short|long] | quota | niches | calendar-add ... | plan-week"""
import argparse
import json
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from shortsgen import niches, ops, quota, schedule, store  # noqa: E402
from shortsgen.config import load_settings  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mock", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("health", "stats", "maintain", "approvals", "quota", "plan-week", "clips", "radar", "weekly", "best-times"):
        sub.add_parser(c)
    a1 = sub.add_parser("approve")
    a1.add_argument("id")
    a1.add_argument("--at", help="publish time (ISO); default now")
    r1 = sub.add_parser("reject")
    r1.add_argument("id")
    s1 = sub.add_parser("slot")
    s1.add_argument("--mode", default="short")
    n1 = sub.add_parser("niches")
    n1.add_argument("--add", nargs=2, metavar=("MODE", "NICHE"))
    n1.add_argument("--duration", default="")
    n1.add_argument("--count", type=int, default=0)
    n1.add_argument("--categories", default="")
    n1.add_argument("--description", default="")
    c1 = sub.add_parser("calendar-add")
    for k in ("date", "slot", "mode", "topic", "niche", "format", "style", "series", "part", "when"):
        c1.add_argument(f"--{k}")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    if a.mock:
        os.environ.update(UPLOAD_MOCK="1", STORE_LOCAL="1", NOTIFY_DRY_RUN="1")
    s = load_settings()
    if a.cmd == "health":
        r = ops.health()
        print(json.dumps(r, indent=2, default=str))
        return 0 if r["ok"] else 1
    out = {"stats": lambda: ops.stats(), "maintain": ops.maintain, "approvals": ops.approvals,
           "quota": lambda: {"pacific_day": str(quota.pacific_now().date()), "used": quota.used(),
                             "remaining": quota.remaining(s), "summary": quota.day_summary()},
           "plan-week": lambda: quota.plan_week(s, len(store.list_items("clip"))),
           "clips": lambda: ops.post_clips(s, force=True),
           "radar": lambda: __import__("shortsgen.radar", fromlist=["run"]).run(),
           "weekly": lambda: __import__("shortsgen.weekly", fromlist=["run"]).run(),
           "best-times": lambda: __import__("shortsgen.besttime", fromlist=["update"]).update(),
           "approve": lambda: ops.approve(a.id, a.at),
           "reject": lambda: ops.reject(a.id),
           "slot": lambda: schedule.next_slot(a.mode, s),
           "niches": lambda: (niches.add(a.add[0], a.add[1], a.description, a.categories.split(",") if a.categories else [],
                                         a.duration, a.count) if a.add else
                              {"short": niches.status("short"), "long": niches.status("long")}),
           "calendar-add": lambda: schedule.add_calendar({k: getattr(a, k) for k in ("date", "slot", "mode", "topic", "niche",
                                                                                     "format", "style", "series", "part", "when")
                                                          if getattr(a, k)}),
           }[a.cmd]()
    print(json.dumps(out, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
