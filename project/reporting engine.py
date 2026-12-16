"""Automated Reporting Engine (single file, Python 3.10+).

  python reporting_engine.py sample                    create sample operations.csv
  python reporting_engine.py run operations            report on all data
  python reporting_engine.py run operations --start 2026-12-08 --end 2026-12-14
  python reporting_engine.py run operations --last-days 7

The commands above need no installs. For the web API:
  pip install fastapi uvicorn
  set REPORTING_API_KEY  (macOS/Linux: export REPORTING_API_KEY=long-random-key)
                         (PowerShell:  $env:REPORTING_API_KEY="long-random-key")
  python reporting_engine.py serve                     then open http://127.0.0.1:8000/docs

Each report is saved to output/<id>/ as report.html, summary.txt and data.json.
"""
import argparse
import csv
import json
import math
import os
import secrets
import uuid
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = Path(__file__).resolve().parent
OUTPUT = BASE / "output"

# ---------- Configuration: add or edit reports here ----------
# Source types: {"type": "csv", "path": ...}, {"type": "json", "path": ...}
# or {"type": "api", "url": ..., "api_key_env": "NAME_OF_ENV_VARIABLE"}
REPORTS = {
    "operations": {
        "title": "Operations Report",
        "source": {"type": "csv", "path": "operations.csv"},
        "group_by": "team",
        "date_field": "date",
        "metrics": ["tasks_completed", "hours"],
    },
}

SAMPLE = """date,team,tasks_completed,hours
2026-12-01,Support,12,30
2026-12-02,Engineering,8,41
2026-12-04,Finance,5,16
2026-12-08,Support,15,32
2026-12-09,Engineering,11,44
2026-12-10,Engineering,6,38
2026-12-11,Finance,7,18
2026-12-12,Support,n/a,20
"""


# ---------- Collect ----------
def collect(source):
    kind = source["type"]
    if kind == "csv":
        with open(BASE / source["path"], newline="", encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))
    if kind == "json":
        rows = json.loads((BASE / source["path"]).read_text(encoding="utf-8"))
    elif kind == "api":
        rows = fetch(source)
    else:
        raise ValueError(f"Unknown source type: {kind}")
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError("Source must provide a list of objects")
    return rows


def fetch(source, page=200):
    """Read a paginated (limit/offset) JSON list endpoint."""
    env = source.get("api_key_env")
    headers = {"X-API-Key": os.environ[env]} if env else {}
    rows = []
    while True:
        query = urlencode({"limit": page, "offset": len(rows)})
        with urlopen(Request(f"{source['url']}?{query}", headers=headers), timeout=30) as r:
            batch = json.load(r)
        if not isinstance(batch, list):
            raise ValueError("API must return a JSON list")
        rows += batch
        if len(batch) < page:
            return rows


# ---------- Process ----------
def parse_number(value):
    if value is None or str(value).strip() == "":
        return 0.0
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("not finite")
    return number


def totals(rows, metrics):
    return {"count": len(rows),
            **{m: round(sum(r[m] for r in rows), 2) for m in metrics}}


def analyse(rows, cfg, start=None, end=None):
    if (start is None) != (end is None):
        raise ValueError("Give both start and end, or neither")
    if start and (not cfg.get("date_field") or start > end):
        raise ValueError("Invalid period, or report has no date_field")
    metrics = cfg.get("metrics", [])
    good, rejected = [], 0
    for row in rows:
        try:
            item = {"group": str(row.get(cfg["group_by"]) or "Unspecified")}
            if cfg.get("date_field"):
                item["date"] = date.fromisoformat(str(row[cfg["date_field"]])[:10])
            item.update({m: parse_number(row.get(m)) for m in metrics})
            good.append(item)
        except (KeyError, TypeError, ValueError, OverflowError):
            rejected += 1
    current, previous = good, None
    if start:
        current = [r for r in good if start <= r["date"] <= end]
        first = start - (end - start + timedelta(days=1))
        previous = totals([r for r in good if first <= r["date"] < start], metrics)
    groups = {}
    for row in current:
        groups.setdefault(row["group"], []).append(row)
    table = [{"group": g, **totals(members, metrics)} for g, members in groups.items()]
    table.sort(key=lambda r: (-r["count"], r["group"]))
    return {"totals": totals(current, metrics), "previous": previous, "groups": table,
            "metrics": metrics, "received": len(rows), "rejected": rejected}


# ---------- Render ----------
def fmt(value):
    return f"{value:,.2f}".removesuffix(".00")


def label(name):
    return "records" if name == "count" else name.replace("_", " ")


def change(now, before):
    if now == before:
        return "no change"
    direction = "up" if now > before else "down"
    if before == 0:
        return f"{direction} from 0"
    return f"{direction} {abs(now - before) / abs(before) * 100:.1f}% from {fmt(before)}"


def summarise(title, period, result):
    lines = [f"{title} ({period})"]
    for key, value in result["totals"].items():
        line = f"- Total {label(key)}: {fmt(value)}"
        if result["previous"]:
            line += f" ({change(value, result['previous'][key])})"
        lines.append(line)
    if result["groups"]:
        top = result["groups"][0]["count"]
        leaders = ", ".join(g["group"] for g in result["groups"] if g["count"] == top)
        lines.append(f"- Most records: {leaders} ({top})")
    else:
        lines.append("- No data for this period.")
    if result["rejected"]:
        lines.append(f"- Data quality: {result['rejected']} of {result['received']} "
                     "rows were invalid and excluded from all figures.")
    return "\n".join(lines) + "\n"


def html_report(title, summary, result):
    keys = ["count", *result["metrics"]]
    head = "".join(f"<th>{escape(label(k).title())}</th>" for k in ["group", *keys])
    body = "".join(
        f"<tr><td>{escape(g['group'])}</td>" + "".join(f"<td>{fmt(g[k])}</td>" for k in keys)
        + "</tr>" for g in result["groups"])
    heading, *points = summary.splitlines()
    items = "".join(f"<li>{escape(p[2:])}</li>" for p in points)
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><title>{escape(title)}</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:800px;margin:40px auto;padding:0 16px}}
table{{border-collapse:collapse;width:100%}}th,td{{border-bottom:1px solid #ccc;padding:8px;text-align:right}}
th:first-child,td:first-child{{text-align:left}}</style>
<h1>{escape(title)}</h1><p>{escape(heading)}</p>
<h2>Summary</h2><ul>{items}</ul>
<h2>Breakdown</h2><table><tr>{head}</tr>{body}</table></html>
"""


# ---------- Run ----------
def run(name, start=None, end=None):
    cfg = REPORTS[name]
    result = analyse(collect(cfg["source"]), cfg, start, end)
    summary = summarise(cfg["title"], f"{start} to {end}" if start else "all data", result)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    report_id = f"{name}-{stamp}-{uuid.uuid4().hex[:6]}"
    folder = OUTPUT / report_id
    folder.mkdir(parents=True)
    (folder / "report.html").write_text(html_report(cfg["title"], summary, result), encoding="utf-8")
    (folder / "summary.txt").write_text(summary, encoding="utf-8")
    (folder / "data.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return {"id": report_id, "summary": summary, "folder": str(folder)}


# ---------- Web API ----------
def create_app():
    from fastapi import Depends, FastAPI, HTTPException, Security
    from fastapi.responses import FileResponse
    from fastapi.security import APIKeyHeader

    header = APIKeyHeader(name="X-API-Key", auto_error=False)

    def auth(key: str | None = Security(header)):
        expected = os.environ.get("REPORTING_API_KEY", "")
        if not expected:
            raise HTTPException(503, "REPORTING_API_KEY is not set")
        if not key or not secrets.compare_digest(key.encode(), expected.encode()):
            raise HTTPException(401, "Invalid or missing API key")

    app = FastAPI(title="Automated Reporting Engine", dependencies=[Depends(auth)])

    @app.get("/reports")
    def available():
        return {name: cfg["title"] for name, cfg in REPORTS.items()}

    @app.post("/reports/{name}", status_code=201)
    def generate(name: str, start: date | None = None, end: date | None = None):
        if name not in REPORTS:
            raise HTTPException(404, "Unknown report")
        try:
            out = run(name, start, end)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        except (OSError, KeyError):
            raise HTTPException(502, "Could not read the data source")
        return {"id": out["id"], "summary": out["summary"]}

    @app.get("/results/{report_id}")
    def download(report_id: str):
        # Only serve folders that really are direct children of output/
        ids = {p.name for p in OUTPUT.iterdir()} if OUTPUT.is_dir() else set()
        if report_id not in ids:
            raise HTTPException(404, "Report not found")
        return FileResponse(OUTPUT / report_id / "report.html")

    return app


# ---------- Command line ----------
def main():
    parser = argparse.ArgumentParser(description="Automated Reporting Engine")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("sample", help="create sample data")
    commands.add_parser("serve", help="start the web API")
    report = commands.add_parser("run", help="generate a report")
    report.add_argument("report", choices=REPORTS)
    report.add_argument("--start", type=date.fromisoformat)
    report.add_argument("--end", type=date.fromisoformat)
    report.add_argument("--last-days", type=int, help="complete days ending yesterday")
    args = parser.parse_args()

    if args.command == "sample":
        path = BASE / "operations.csv"
        if path.exists():
            parser.error(f"{path} already exists; not overwriting it")
        path.write_text(SAMPLE, encoding="utf-8")
        print("Created", path)
    elif args.command == "serve":
        import uvicorn
        uvicorn.run(create_app(), host="127.0.0.1", port=8000)
    else:
        if args.last_days is not None:
            if args.start or args.end or args.last_days < 1:
                parser.error("use a positive --last-days, or --start and --end")
            args.end = date.today() - timedelta(days=1)
            args.start = args.end - timedelta(days=args.last_days - 1)
        try:
            out = run(args.report, args.start, args.end)
        except (OSError, KeyError, ValueError) as exc:
            parser.error(f"could not generate report: {exc}")
        print(out["summary"])
        print("Saved to", out["folder"])


if __name__ == "__main__":
    main()
