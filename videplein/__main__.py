"""Command line: python -m videplein {fetch,load,propose,review,execute,log,backtest,evaluate}

Shape from guillaumevele/ahead-of-time-demo (MIT), aot/__main__.py.
"""

from __future__ import annotations

import argparse
import json
import sys

import pandas as pd

from . import agent, approval, backtest, config as C, tracing
from .store import Store


def main() -> int:
    ap = argparse.ArgumentParser(prog="videplein")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("fetch", help="download the Velib' dataset from Hugging Face into data/velib (~95 MB)")
    sub.add_parser("load", help="build the ClickHouse tables from data/velib")
    sub.add_parser("check-clickhouse", help="test the configured SQL connection without creating tables")
    sub.add_parser("daily-init", help="create the hourly Vélib tables and block-alert view")
    sub.add_parser("daily-import", help="bootstrap hourly history from downloaded raw GBFS snapshots")
    sub.add_parser("daily-stations", help="import station names and coordinates for the hourly replay")
    sub.add_parser("daily-capture", help="capture the latest official Vélib GBFS snapshot")
    daily_parser = sub.add_parser("daily-forecast", help="publish the 04:00 Timestral-28M forecast")
    daily_parser.add_argument("--at", help="historical 04:00 Europe/Paris origin for a replay")
    p = sub.add_parser("propose", help="run the agent once; writes a proposal, executes nothing")
    p.add_argument("--at", default="2026-12-04 08:00", help="forecast origin, Paris time")
    p.add_argument("--allow-untraced", action="store_true", help="run even if Langfuse is not configured")
    r = sub.add_parser("review", help="human decision on a proposal (interactive terminal only)")
    r.add_argument("id")
    e = sub.add_parser("execute", help="dry-run an approved plan")
    e.add_argument("id")
    sub.add_parser("log", help="print the action log")
    sub.add_parser("backtest", help="held-out week backtest (PROTOCOL.md), ~20 min")
    v = sub.add_parser("evaluate", help="three-arm paired eval (none, greedy, llm) on the 28 held-out origins")
    v.add_argument("--arms", default="none,greedy,llm", help="comma-separated subset of none,greedy,llm")
    v.add_argument("--limit", type=int, default=None, help="first N origins only (smoke test; writes no results)")
    v.add_argument("--no-langfuse", action="store_true", help="do not log the dataset and experiment runs")
    v.add_argument("--allow-untraced", action="store_true", help="run the llm arm even if Langfuse is not configured")
    v.add_argument("--readback", metavar="ISO_UTC", default=None,
                   help="only count the scores and observations Langfuse stored since this time, then exit")
    args = ap.parse_args()

    if args.cmd == "fetch":
        from huggingface_hub import snapshot_download

        path = snapshot_download(C.DATASET, repo_type="dataset", local_dir=C.DATA,
                                 allow_patterns=["stations.csv", "snapshots/*.parquet"])
        print(f"dataset in {path}")
        return 0
    if args.cmd == "backtest":
        out = backtest.run()
        print(json.dumps({k: v for k, v in out.items() if k != "per_origin"}, indent=2))
        return 0

    if args.cmd == "evaluate":
        from datetime import datetime

        from . import evaluate

        if args.readback:
            print(json.dumps(evaluate.readback(datetime.fromisoformat(args.readback)), indent=2))
            return 0
        arms = tuple(a.strip() for a in args.arms.split(",") if a.strip())
        if not set(arms) <= set(evaluate.ARMS) or "none" not in arms:
            print(f"refused: arms must include none and be among {evaluate.ARMS}", file=sys.stderr)
            return 2
        try:
            evaluate.run(arms=arms, allow_untraced=args.allow_untraced, langfuse=not args.no_langfuse,
                         limit=args.limit)
        except tracing.UntracedRunError as err:
            print(f"refused: {err}", file=sys.stderr)
            return 2
        return 0

    if args.cmd == "check-clickhouse":
        store = Store.configured(init_schema=False)
        try:
            print(store.df("SELECT version() AS version").to_string(index=False))
        finally:
            store.close()
        return 0

    if args.cmd.startswith("daily-"):
        from . import daily

        store = Store.configured(init_schema=False)
        try:
            daily.init(store)
            if args.cmd == "daily-import":
                print(json.dumps({"stations": daily.import_stations(store),
                                  "hourly_rows_written": daily.import_archive(store)}))
            elif args.cmd == "daily-stations":
                print(json.dumps({"stations": daily.import_stations(store)}))
            elif args.cmd == "daily-capture":
                print(json.dumps({"hourly_rows_written": daily.capture(store)}))
            elif args.cmd == "daily-forecast":
                print(json.dumps(daily.forecast(store, at=args.at)))
        finally:
            store.close()
        return 0

    store = Store.configured()
    try:
        if args.cmd == "load":
            print(store.load())
        elif args.cmd == "propose":
            try:
                res = agent.propose(store, tracing.from_env(), pd.Timestamp(args.at, tz=C.TZ),
                                    allow_untraced=args.allow_untraced)
            except tracing.UntracedRunError as err:
                print(f"refused: {err}", file=sys.stderr)
                return 2
            print(json.dumps(res, indent=2, default=str))
            if res["status"] == "proposed":
                print(f"\nNothing was executed. A human must run: python -m videplein review {res['id']}")
        elif args.cmd == "review":
            if not sys.stdin.isatty():
                print("refused: review needs an interactive terminal", file=sys.stderr)
                return 2
            prop = store.proposal(args.id)
            if prop is None:
                print(f"no proposal with id {args.id}", file=sys.stderr)
                return 1
            print(json.dumps(prop, indent=2, default=str))
            operator = input("Dispatcher name: ")
            typed = input(f"Type '{approval.confirmation_phrase(args.id)}' to approve, anything else rejects: ")
            print(approval.decide(store, args.id, operator, typed))
        elif args.cmd == "execute":
            try:
                print(approval.execute(store, args.id))
            except approval.ApprovalError as err:
                print(f"refused: {err}", file=sys.stderr)
                return 2
        elif args.cmd == "log":
            ev = store.events()
            print(ev.to_string(index=False) if not ev.empty else "(empty)")
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
