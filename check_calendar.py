#!/usr/bin/env python3
"""Sanity-check a freshly fetched calendar_data.json before it is committed.

A truncated fetch does not error out: the pages still build, they are just
missing days. These checks (see UPDATE.md §3) catch that, and exit non-zero so
CI refuses to commit bad data.

usage: check_calendar.py NEW.json [PREVIOUS.json] [--allow-drop]
  PREVIOUS.json  the last committed data; enables the "no big drop" check
  --allow-drop   skip that check (use after deliberately narrowing the window)
"""
import json
import os
import re
import sys
from datetime import date, timedelta

PROBES = ("AAPL.US", "MSFT.US", "AMZN.US", "NVDA.US", "700.HK")
MIN_KEEP = 0.8          # each market must keep ≥ 80% of the previous event count
MIN_NAME_EN = 0.98      # share of events with an English name
TAIL_SLACK_DAYS = 90    # data may thin out near END_DATE, but not vanish this early


def end_date():
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fetch_calendar.py")).read()
    return date.fromisoformat(re.search(r'^END_DATE = "([\d-]+)"', src, re.M).group(1))


def stats(data):
    ev = [i for x in data for i in x["infos"]]
    return {
        "days": len(data),
        "events": len(ev),
        "US": sum(1 for i in ev if i["market"] == "US"),
        "HK": sum(1 for i in ev if i["market"] == "HK"),
        "first": data[0]["date"] if data else "",
        "last": data[-1]["date"] if data else "",
        "name_en": sum(1 for i in ev if i.get("name_en")),
    }


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    allow_drop = "--allow-drop" in sys.argv
    new = json.load(open(args[0]))
    prev = json.load(open(args[1])) if len(args) > 1 and os.path.exists(args[1]) else None

    s = stats(new)
    errors, lines = [], []
    lines.append(f"{s['days']} days, {s['events']} events (US {s['US']} / HK {s['HK']}), "
                 f"{s['first']} → {s['last']}")
    if not s["events"]:
        errors.append("no events at all")
    else:
        # 1. date range reaches close to END_DATE
        floor = end_date() - timedelta(days=TAIL_SLACK_DAYS)
        if date.fromisoformat(s["last"]) < floor:
            errors.append(f"data ends {s['last']}, earlier than {floor} (END_DATE − {TAIL_SLACK_DAYS}d)")

        # 2. truncation fingerprint: a dense US day followed by a day with 0 US events
        us = [(x["date"], sum(1 for i in x["infos"] if i["market"] == "US")) for x in new]
        cliffs = [(a, na, b) for (a, na), (b, nb) in zip(us, us[1:]) if na >= 80 and nb == 0]
        if cliffs:
            errors.append(f"US cliffs (≥80 then 0): {cliffs}")
        lines.append(f"cliffs: {cliffs or 'none'}")

        # 3. mega-cap probes — they sit on the densest days
        for sym in PROBES:
            hits = [x["date"] for x in new for i in x["infos"] if i["symbol"] == sym]
            lines.append(f"  {sym}: {hits or 'MISSING'}")
            if not hits:
                errors.append(f"{sym} missing")

        # 4. English names resolved
        share = s["name_en"] / s["events"]
        lines.append(f"English names: {s['name_en']}/{s['events']} ({share:.1%})")
        if share < MIN_NAME_EN:
            errors.append(f"only {share:.1%} of events have an English name")

        # 5. no sudden drop against the last committed data
        if prev is not None:
            p = stats(prev)
            lines.append(f"previous: {p['events']} events (US {p['US']} / HK {p['HK']})")
            for k in ("US", "HK"):
                if p[k] and s[k] < p[k] * MIN_KEEP:
                    msg = f"{k} events fell {p[k]} → {s[k]} (< {MIN_KEEP:.0%})"
                    if allow_drop:
                        lines.append(f"  (allowed) {msg}")
                    else:
                        errors.append(msg)

    report = "\n".join(lines + [""] + [f"FAIL: {e}" for e in errors] + (["OK"] if not errors else []))
    print(report)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write("### calendar_data.json check\n\n```\n" + report + "\n```\n")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
