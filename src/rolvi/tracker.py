"""Job application tracker: log each job, add our money math, report per job or end of day.

Rule: a posted salary is never made up. If the post has no pay, the posted columns stay empty
and the market estimate goes in its own columns.
"""

import csv
import io
import sqlite3
from datetime import date, datetime
from pathlib import Path

from . import config as C
from . import engine
from . import settings as S
from .export import SAMPLE_WARNING, default_folder, safe_folder, unique_path, write_file

DEMO_NOTE = ("These numbers use DEMO data (not real). Say so to the user before showing any numbers. "
             "Real data downloads on start; the user can also run: rolvi download-data")

SCHEMA = """
CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date_applied TEXT, company TEXT, title TEXT, city TEXT, state TEXT, country TEXT, currency TEXT,
    office_zip TEXT, home_zip TEXT,
    work_mode TEXT, office_days REAL, link TEXT,
    posted_min REAL, posted_max REAL, pay_source TEXT,
    market_median REAL, market_scope TEXT, market_records INTEGER, market_note TEXT,
    plan TEXT, take_home_posted REAL, take_home_market REAL,
    living_monthly REAL, cost_basis TEXT, commute_yearly REAL, moving_cost REAL,
    left_over_y1_posted REAL, left_over_y1_market REAL, calc_note TEXT,
    visa_year INTEGER, visa_approvals INTEGER, visa_denials INTEGER, visa_matched TEXT,
    layoff_notices INTEGER, last_layoff_date TEXT, layoff_matched TEXT,
    status TEXT, status_date TEXT, notes TEXT, data_version TEXT, created_at TEXT
);
"""

COLUMNS = [
    "id", "date_applied", "company", "title", "city", "state", "country", "currency", "office_zip",
    "home_zip", "work_mode", "office_days", "link", "posted_min", "posted_max", "pay_source", "market_median",
    "market_scope", "market_records", "market_note", "plan", "take_home_posted", "take_home_market",
    "living_monthly", "cost_basis", "commute_yearly", "moving_cost", "left_over_y1_posted",
    "left_over_y1_market", "calc_note", "visa_year", "visa_approvals", "visa_denials",
    "visa_matched", "layoff_notices", "last_layoff_date", "layoff_matched", "status",
    "status_date", "notes", "data_version",
]

# Columns added after v0.3 (old databases get them on first use).
NEW_COLUMNS = {"market_note": "TEXT", "country": "TEXT", "currency": "TEXT", "cost_basis": "TEXT",
               "visa_approvals": "INTEGER", "visa_denials": "INTEGER", "home_zip": "TEXT"}

WORK_MODES = ("onsite", "hybrid", "remote")


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    have = {r[1] for r in conn.execute("PRAGMA table_info(applications)")}
    added = [col for col in NEW_COLUMNS if col not in have]
    for col in added:
        conn.execute(f"ALTER TABLE applications ADD COLUMN {col} {NEW_COLUMNS[col]}")
    if added:  # rows from before v0.4 were all US jobs
        conn.execute("UPDATE applications SET country='US', currency='USD' WHERE country IS NULL")
        conn.execute("UPDATE applications SET cost_basis='ZIP data' WHERE cost_basis IS NULL "
                     "AND living_monthly IS NOT NULL")
        if "visa_approvals" in added:  # old visa columns had a different meaning
            conn.execute("UPDATE applications SET visa_matched='logged before v0.4, re-log to refresh' "
                         "WHERE visa_matched IS NOT NULL")
        conn.commit()


def _today() -> str:
    return date.today().isoformat()


def _check_status(status: str) -> str:
    for st in C.STATUSES:
        if status.strip().lower() == st.lower():
            return st
    raise ValueError(f"Status must be one of: {', '.join(C.STATUSES)}")


COUNTRY_ALIASES = {"usa": "US", "united states of america": "US", "america": "US", "uk": "GB",
                   "england": "GB", "britain": "GB", "great britain": "GB"}


def find_country(conn, country: str | None) -> dict | None:
    """'India', 'in', 'UK' -> country row. None if we have no data for it."""
    if not country:
        return None
    key = " ".join(country.lower().split())
    code = COUNTRY_ALIASES.get(key, key)
    r = conn.execute("SELECT * FROM countries WHERE lower(code)=? OR lower(name)=?",
                     (code.lower(), key)).fetchone()
    return dict(r) if r else None


def fx_rate(conn, currency: str | None) -> float | None:
    if not currency:
        return None
    r = conn.execute("SELECT per_usd FROM fx_rates WHERE currency=?", (currency.upper(),)).fetchone()
    return r["per_usd"] if r else None


def _world_math(conn, row: dict, monthly_costs: float | None) -> None:
    """Outside the US: cost of living only. No taxes, take home or money left over."""
    row["plan"] = "outside US"
    row["calc_note"] = "Outside US: taxes, take home and money left over are not calculated."
    if monthly_costs:
        row.update(living_monthly=round(monthly_costs), cost_basis="your input")
        return
    c = conn.execute("SELECT price_level FROM countries WHERE code=?", (row["country"],)).fetchone()
    rate = fx_rate(conn, row["currency"])
    if not c or not rate:
        row["calc_note"] += " No cost estimate for this country yet: add your own monthly costs."
        return
    base = conn.execute("SELECT SUM(monthly_single) FROM national_costs").fetchone()[0]  # US avg incl. rent
    row.update(living_monthly=round(base * c["price_level"] * rate), cost_basis="country estimate")


def _money_math(conn, row: dict, home_zip: str, s: dict) -> None:
    """Fill take home, costs and left over. Unknown parts stay empty (None), never 0."""
    remote = row["work_mode"] == "remote"
    days = 0 if remote else row["office_days"]
    home = engine.zip_info(conn, home_zip)
    commute_known = True
    if remote:
        live_zip, plan, commute, move = home_zip, "remote", 0, 0
        row["city"], row["state"] = row["city"] or home["city"], row["state"] or home["state"]
    elif not row["office_zip"]:
        live_zip, plan, commute, move = home_zip, "unknown office", None, 0
        commute_known = False
        row["calc_note"] = ("No office ZIP: commute unknown, so money left over is not calculated. "
                            "Add the office ZIP to get it.")
    else:
        dist = engine.distance_miles(conn, home_zip, row["office_zip"])
        if dist <= s["far_office_miles"]:
            live_zip, plan, move = home_zip, "stay", 0
            commute = engine.commute_cost(conn, home_zip, row["office_zip"], days, s)["yearly_cost"]
        else:
            live_zip, plan = row["office_zip"], "move"
            move = engine.moving_cost(conn, home_zip, row["office_zip"], 1, s)["total_estimate"]
            commute = round(s["local_commute_miles"] * 2 * days * s["work_weeks"] * s["mileage_rate"])
    live = engine.zip_info(conn, live_zip)
    living = engine.living_costs(conn, live_zip)["monthly"]["total_monthly"]
    row.update(plan=plan, living_monthly=living, commute_yearly=commute, moving_cost=move,
               cost_basis="ZIP data")
    yearly_cost = living * 12 + commute + move if commute_known else None

    posted = [v for v in (row["posted_min"], row["posted_max"]) if v]
    if posted:
        mid = sum(posted) / len(posted)
        row["take_home_posted"] = engine.take_home(mid, live["state"], 0, s, conn, live_zip, row["office_zip"], days)["take_home_yearly"]
        if yearly_cost is not None:
            row["left_over_y1_posted"] = round(row["take_home_posted"] - yearly_cost)

    if row["title"]:
        st = row["state"] or live["state"]
        mp = engine.market_pay(conn, row["title"], st, row["city"], row.get("office_zip"))
        if mp.get("records"):
            row.update(market_median=mp["median"], market_scope=mp["scope"], market_records=mp["records"])
            notes = []
            if mp.get("confidence") == "low":
                notes.append(f"LOW DATA ({mp['records']} record{'s' if mp['records'] > 1 else ''})")
            if mp["matched_as"] != (row["title"] or "").lower():
                notes.append(f"matched as {mp['matched_as']}")
            row["market_note"] = "; ".join(notes) or None
            row["take_home_market"] = engine.take_home(mp["median"], live["state"], 0, s, conn, live_zip, row["office_zip"],
                                                      days)["take_home_yearly"]
            if yearly_cost is not None:
                row["left_over_y1_market"] = round(row["take_home_market"] - yearly_cost)


def _not_found(conn, company: str, result: dict, what: str) -> str:
    """Known company with nothing on file vs. a name we don't have at all."""
    if engine.is_known_employer(conn, company):
        return f"no {what} on file for this company"
    tip = f" Did you mean: {', '.join(result['did_you_mean'])}?" if result.get("did_you_mean") else ""
    return "company not in data yet." + tip


def _company_facts(conn, row: dict, prefs: dict) -> None:
    """Facts only when tracking is on, US jobs only. Not found = empty counts, never 0."""
    if row["country"] != "US":
        if prefs["track_visa"]:
            row["visa_matched"] = "US only"
        if prefs["track_layoffs"]:
            row["layoff_matched"] = "US only"
        return
    if prefs["track_visa"]:
        v = engine.visa_filings(conn, row["company"])
        if not v["found"]:
            row["visa_matched"] = _not_found(conn, row["company"], v, "H-1B sponsorship")
        else:
            latest = v["by_year"][0]
            row.update(visa_matched=", ".join(v["matched_names"]), visa_year=latest["fiscal_year"],
                       visa_approvals=latest["approvals"], visa_denials=latest["denials"])
    if prefs["track_layoffs"]:
        lh = engine.layoff_history(conn, row["company"])
        if not lh["found"]:
            row["layoff_matched"] = _not_found(conn, row["company"], lh, "WARN notices")
        else:
            row["layoff_matched"] = ", ".join(lh["matched_names"])
            row["layoff_notices"] = lh["total_notices"]
            row["last_layoff_date"] = lh["last_notice_date"]


LOW_DATA_NOTE = ("If market_note says LOW DATA, tell the user that market pay is based on very few "
                 "records and to use it with care.")


def _next_step(mode: str) -> str:
    if mode == "per_job":
        return ("Report mode is per_job. Show the user this job's report now: pay (say if posted or "
                "market estimate), take home, living costs, commute or move, left over year 1, and "
                "visa/layoff facts only if those columns are filled. Mention numbers are estimates.")
    return ("Report mode is end_of_day. Tell the user in one line that the job is logged (company, "
            "title). Do not show the full report. Remind them to say \"today's report\" when they "
            "are done applying.")


def log_application(conn, company: str, title: str | None = None, office_zip: str | None = None,
                    work_mode: str | None = None, office_days: float | str | None = None,
                    posted_min: float | None = None, posted_max: float | None = None,
                    link: str | None = None, date_applied: str | None = None,
                    status: str = "Applied", notes: str | None = None,
                    home_zip: str | None = None, city: str | None = None,
                    country: str | None = None, currency: str | None = None,
                    monthly_costs: float | None = None, note_by: str = "me") -> dict:
    ensure(conn)
    s, _ = S.resolve()
    prefs = S.prefs()
    home = home_zip or prefs["home_zip"]
    # Where is the job? A ZIP means US. Otherwise use the country given (default US).
    ctry = find_country(conn, country) if country else None
    if office_zip or not country or (ctry and ctry["code"] == "US"):
        code, cur = "US", "USD"
    elif ctry:
        code, cur = ctry["code"], ctry["currency"]
    else:
        code, cur = engine.clean(country).upper()[:40], None  # country we have no data for
    cur = (currency or cur or "").upper() or None
    if code == "US" and not home:
        raise ValueError("Home ZIP not set. Run set_preferences home_zip <your ZIP> once, "
                         "or pass home_zip.")
    assumed = None
    kind = engine.parse_office_days(office_days)
    if kind[0] == "range":            # the post says e.g. 2-3 days: plan with the low end, say so
        office_days, assumed = kind[1], f"Post says {kind[1]:g}-{kind[2]:g} office days; used {kind[1]:g}."
    elif kind[0] == "fixed":
        office_days = kind[1]
    else:
        office_days = None
    if not work_mode:
        work_mode = "remote" if office_days == 0 else "onsite" if office_days == 5 else "hybrid"
    work_mode = work_mode.lower()
    if work_mode not in WORK_MODES:
        raise ValueError(f"work_mode must be one of: {', '.join(WORK_MODES)}")
    if office_days is None:
        office_days = {"onsite": 5, "hybrid": engine.ASSUMED_OFFICE_DAYS, "remote": 0}[work_mode]
        if work_mode == "hybrid":
            assumed = f"Office days not given: assumed {engine.ASSUMED_OFFICE_DAYS} a week."
    if posted_min and posted_max and posted_min > posted_max:
        posted_min, posted_max = posted_max, posted_min
    if date_applied:
        try:
            date_applied = date.fromisoformat(date_applied).isoformat()
        except ValueError as e:
            raise ValueError("date_applied must look like 2026-12-09") from e

    row = {c: None for c in COLUMNS if c != "id"}
    row.update(date_applied=date_applied or _today(), company=engine.clean(company), title=engine.clean(title),
               city=engine.clean(city), country=code, currency=cur,
               office_zip=office_zip, home_zip=home if code == "US" else None, work_mode=work_mode, office_days=office_days, link=link,
               posted_min=posted_min, posted_max=posted_max,
               pay_source="posted" if (posted_min or posted_max) else "not listed",
               status=_check_status(status), status_date=_today(),
               notes=note_line(notes, note_by) if notes and str(notes).strip() else None)
    if office_zip:
        try:
            z = engine.zip_info(conn, office_zip)
            row.update(city=z["city"], state=z["state"])
        except ValueError:
            pass
    if code != "US":
        _world_math(conn, row, monthly_costs)
    else:
        try:
            _money_math(conn, row, home, s)
        except ValueError as e:  # ZIP not in data yet: still log the job
            row["calc_note"] = f"Not calculated: {e}"
    _company_facts(conn, row, prefs)
    from .db import data_version
    row["data_version"] = data_version(conn)

    cols = list(row)
    cur = conn.execute(f"INSERT INTO applications ({','.join(cols)}, created_at) VALUES "
                       f"({','.join('?' * len(cols))}, ?)", [row[c] for c in cols] + [datetime.now().isoformat()])
    conn.commit()
    saved = get(conn, cur.lastrowid)
    sample = saved["data_version"] == "sample"
    return {
        "logged": saved,
        "report_mode": prefs["report_mode"],
        "data_warning": DEMO_NOTE if sample else None,
        "assumptions": assumed,
        "next_step": (DEMO_NOTE + " " if sample else "") + (f"Tell the user: {assumed} " if assumed else "")
        + _next_step(prefs["report_mode"])
                     + (" " + LOW_DATA_NOTE if prefs["report_mode"] == "per_job" else ""),
        "notes": ("Posted pay columns are empty when the job post has no salary; market estimate "
                  "columns are separate. Money is in the job's own currency. " + C.DISCLAIMER),
    }


def get(conn, app_id: int) -> dict:
    ensure(conn)
    r = conn.execute("SELECT * FROM applications WHERE id=?", (app_id,)).fetchone()
    if not r:
        raise ValueError(f"No application with id {app_id}")
    return {k: r[k] for k in COLUMNS}


def note_line(text: str, by: str = "me") -> str:
    """One dated note. Notes written by the AI on its own start with 'AI:' so the user can tell."""
    text = " ".join(str(text).split())
    if not text:
        raise ValueError("The note is empty.")
    if by not in ("me", "ai"):
        raise ValueError("by must be 'me' or 'ai'")
    return f"{_today()}: {'AI: ' if by == 'ai' else ''}{text}"


def add_note(conn, app_id: int, text: str, by: str = "me") -> dict:
    """Add a dated note to a job. Notes are only ever added, never replaced."""
    current = get(conn, app_id)
    line = note_line(text, by)
    notes = f"{current['notes']}\n{line}" if current.get("notes") else line
    conn.execute("UPDATE applications SET notes=? WHERE id=?", (notes, app_id))
    conn.commit()
    return {"added": line, "notes": notes, "id": app_id,
            "next_step": "Tell the user the note was added to "
                         f"{current['company']}{' - ' + current['title'] if current.get('title') else ''}."}


def update_application(conn, app_id: int, status: str | None = None, notes: str | None = None,
                       posted_min: float | None = None, posted_max: float | None = None,
                       link: str | None = None) -> dict:
    current = get(conn, app_id)
    changes = {}
    if status:
        changes["status"] = _check_status(status)
        changes["status_date"] = _today()
    if notes:  # added as a new dated line, never replacing earlier notes
        line = note_line(notes)
        changes["notes"] = f"{current['notes']}\n{line}" if current.get("notes") else line
    if link is not None:
        changes["link"] = link
    if posted_min is not None or posted_max is not None:
        changes["posted_min"] = posted_min if posted_min is not None else current["posted_min"]
        changes["posted_max"] = posted_max if posted_max is not None else current["posted_max"]
        changes["pay_source"] = "posted"
    if not changes:
        raise ValueError("Nothing to update. Give status, notes, link or posted pay.")
    conn.execute(f"UPDATE applications SET {', '.join(f'{k}=?' for k in changes)} WHERE id=?",
                 list(changes.values()) + [app_id])
    if "posted_min" in changes:  # recalc posted columns from the home ZIP the job was logged with (US only)
        row = get(conn, app_id)
        home = row.get("home_zip") or S.prefs()["home_zip"]   # jobs logged before this was saved
        if home and row["country"] in ("US", None):
            try:
                s, _ = S.resolve()
                _money_math(conn, row, home, s)
                conn.execute("UPDATE applications SET take_home_posted=?, left_over_y1_posted=? WHERE id=?",
                             (row["take_home_posted"], row["left_over_y1_posted"], app_id))
            except ValueError:
                pass
    conn.commit()
    return {"updated": get(conn, app_id)}


def list_applications(conn, status: str | None = None, date_from: str | None = None,
                      date_to: str | None = None) -> dict:
    ensure(conn)
    q, args = "SELECT * FROM applications WHERE 1=1", []
    if status:
        q += " AND status=?"
        args.append(_check_status(status))
    if date_from:
        q += " AND date_applied>=?"
        args.append(date_from)
    if date_to:
        q += " AND date_applied<=?"
        args.append(date_to)
    rows = [{k: r[k] for k in COLUMNS} for r in conn.execute(q + " ORDER BY date_applied DESC, id DESC", args)]
    by_status = {}
    for r in rows:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1
    return {"count": len(rows), "by_status": by_status, "applications": rows}


def _basis(r: dict):
    if r["left_over_y1_posted"] is not None:
        return r["left_over_y1_posted"], "posted pay"
    if r["left_over_y1_market"] is not None:
        return r["left_over_y1_market"], "market estimate"
    return None, "no pay data"


def sort_currency(conn) -> str:
    """The user's most used currency across all logged jobs (tie: USD if in the tie)."""
    counts = {}
    for (cur,) in conn.execute("SELECT currency FROM applications WHERE currency IS NOT NULL"):
        counts[cur] = counts.get(cur, 0) + 1
    if not counts:
        return "USD"
    top = max(counts.values())
    tied = sorted(c for c, n in counts.items() if n == top)
    return "USD" if "USD" in tied else tied[0]


def _salary_for_sort(conn, j: dict, target: str):
    """Posted pay (midpoint), else market estimate, converted to the sort currency. None if unknown."""
    posted = [v for v in (j["posted_min"], j["posted_max"]) if v]
    if posted:
        amount, cur = sum(posted) / len(posted), j["currency"] or "USD"
    elif j["market_median"]:
        amount, cur = j["market_median"], "USD"
    else:
        return None
    src, dst = fx_rate(conn, cur), fx_rate(conn, target)
    if not src or not dst:
        return None
    return round(amount / src * dst)


def sort_jobs(conn, jobs: list[dict]) -> str:
    """Status first (Offer, Interview, Screening, Applied, Saved, Rejected, Withdrawn),
    then salary high to low. Unknown salary goes last within its status."""
    target = sort_currency(conn)
    for j in jobs:
        j["salary_for_sort"] = _salary_for_sort(conn, j, target)
    jobs.sort(key=lambda j: (C.STATUS_RANK.get(j["status"], 9), j["salary_for_sort"] is None,
                             -(j["salary_for_sort"] or 0)))
    return target


def daily_report(conn, day: str | None = None) -> dict:
    ensure(conn)
    day = day or _today()
    rows = [{k: r[k] for k in COLUMNS} for r in
            conn.execute("SELECT * FROM applications WHERE date_applied=? ORDER BY id", (day,))]
    prefs = S.prefs()
    items = []
    for r in rows:
        left, basis = _basis(r)
        items.append({**r, "left_over_y1": left, "left_over_basis": basis})
    target = sort_jobs(conn, items)
    sample = any(r["data_version"] == "sample" for r in rows)
    return {
        "date": day,
        "count": len(items),
        "with_posted_pay": sum(1 for r in items if r["pay_source"] == "posted"),
        "jobs": items,
        "sort_currency": target,
        "show_visa": prefs["track_visa"],
        "show_layoffs": prefs["track_layoffs"],
        "sample_data": sample,
        "notes": (f"Sorted by status (Offer first), then salary (converted to {target} only for "
                  "sorting; each job shows its own currency). 'market estimate' means the post had "
                  "no pay. Not a company rating. " + C.DISCLAIMER),
        "data_warning": DEMO_NOTE if sample else None,
        "next_step": (DEMO_NOTE + " " if sample else "") + (
            "Show this as a table. Say 'not calculated' where left over is empty (never 0). "
            + LOW_DATA_NOTE + " Offer to export it (md or csv)."),
    }


def money(v, cur) -> str:
    if v is None:
        return "-"
    return f"${v:,.0f}" if (cur or "USD") == "USD" else f"{cur} {v:,.0f}"


def report_markdown(rep: dict, include_notes: bool = True) -> str:
    lines = [f"# Applications report: {rep['date']}", ""]
    if rep["sample_data"]:
        lines += [SAMPLE_WARNING, ""]
    lines.append(f"{rep['count']} jobs logged, {rep['with_posted_pay']} with posted pay. "
                 f"Sorted by status, then salary (compared in {rep.get('sort_currency', 'USD')}).")
    lines.append("")
    head = ["#", "Status", "Company", "Title", "Where", "Mode", "Pay", "Living / month",
            "Left over yr 1", "Plan"]
    if rep["show_visa"]:
        head.append("H-1B (latest yr)")
    if rep["show_layoffs"]:
        head.append("Layoff notices")
    if include_notes:
        head.append("Notes")
    lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for i, j in enumerate(rep["jobs"], 1):
        cur = j.get("currency") or "USD"
        if j["pay_source"] == "posted":
            pay = " - ".join(money(v, cur) for v in (j["posted_min"], j["posted_max"]) if v) + " (posted)"
        elif j["market_median"]:
            pay = f"{money(j['market_median'], 'USD')} (market est.)"
            if j.get("market_note") and "LOW DATA" in j["market_note"]:
                pay += " LOW DATA"
        else:
            pay = "not listed"
        if j["left_over_y1"] is not None:
            left = f"{money(j['left_over_y1'], 'USD')} ({j['left_over_basis']})"
        else:
            left = "not calculated" + (" (outside US)" if j.get("country") not in ("US", None) else "")
        region = j["state"] if j.get("country") in ("US", None) else j.get("country")
        where = ", ".join(x for x in (j["city"], region) if x) or (j["office_zip"] or "-")
        living = (f"{money(j['living_monthly'], cur if j.get('country') not in ('US', None) else 'USD')}"
                  f" ({j.get('cost_basis') or '-'})") if j["living_monthly"] is not None else "-"
        cells = [str(i), j["status"], j["company"], j["title"] or "-", where, j["work_mode"], pay,
                 living, left, j["plan"] or "-"]
        if rep["show_visa"]:
            cells.append(f"{j['visa_approvals']} approved, {j['visa_denials']} denied (FY{j['visa_year']})"
                         if j.get("visa_approvals") is not None else (j["visa_matched"] or "not tracked"))
        if rep["show_layoffs"]:
            cells.append(str(j["layoff_notices"]) if j["layoff_notices"] is not None
                         else (j["layoff_matched"] or "not tracked"))
        if include_notes:
            cells.append((j.get("notes") or "-").replace("\n", "<br>").replace("|", "/"))
        lines.append("| " + " | ".join(cells) + " |")
    lines += ["", f"_{rep['notes']}_", ""]
    return "\n".join(lines)


def rows_csv(rows: list[dict], include_notes: bool = True) -> str:
    buf = io.StringIO()
    cols = COLUMNS if include_notes else [c for c in COLUMNS if c != "notes"]
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def save_text(content: str, name: str, fmt: str, folder: str | None) -> dict:
    out = safe_folder(folder)
    out.mkdir(parents=True, exist_ok=True)
    path = unique_path(out / f"{name}_{datetime.now():%Y%m%d_%H%M%S}.{fmt}")
    write_file(path, content)
    return {"saved_to": str(path), "format": fmt,
            "next_step": f"Tell the user the file was saved to this full path: {path}"}


def export_daily(conn, day: str | None, fmt: str, folder: str | None, include_notes: bool = True) -> dict:
    fmt = fmt.lower().lstrip(".")
    if fmt not in ("md", "csv"):
        raise ValueError("Format must be 'md' or 'csv'")
    rep = daily_report(conn, day)
    content = report_markdown(rep, include_notes) if fmt == "md" else rows_csv(rep["jobs"], include_notes)
    return {**save_text(content, f"rolvi_daily_{rep['date']}", fmt, folder), "content": content}


def export_all(conn, fmt: str = "csv", folder: str | None = None, include_notes: bool = True) -> dict:
    fmt = fmt.lower().lstrip(".")
    if fmt not in ("md", "csv"):
        raise ValueError("Format must be 'md' or 'csv'")
    rows = list_applications(conn)["applications"]
    if fmt == "csv":
        content = rows_csv(rows, include_notes)
    else:
        jobs = [{**r, "left_over_y1": _basis(r)[0], "left_over_basis": _basis(r)[1]} for r in rows]
        target = sort_jobs(conn, jobs)
        rep = {"date": "all", "count": len(rows), "jobs": jobs, "sort_currency": target,
               "with_posted_pay": sum(1 for r in rows if r["pay_source"] == "posted"),
               "show_visa": S.prefs()["track_visa"], "show_layoffs": S.prefs()["track_layoffs"],
               "sample_data": any(r["data_version"] == "sample" for r in rows), "notes": C.DISCLAIMER}
        content = report_markdown(rep, include_notes)
    return {**save_text(content, "rolvi_tracker", fmt, folder), "rows": len(rows),
            "notes_included": include_notes}


def clear_applications(conn, confirm: bool = False) -> dict:
    """Delete every logged job. Needs confirm=True; first call only shows what would be deleted."""
    ensure(conn)
    n = conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0]
    if not confirm:
        return {"would_delete": n, "deleted": 0,
                "next_step": (f"Ask the user to confirm deleting all {n} logged jobs. This cannot be "
                              "undone; suggest export_applications first. Only call again with "
                              "confirm=true after the user says yes.")}
    conn.execute("DELETE FROM applications")
    conn.commit()
    return {"deleted": n, "next_step": f"Tell the user {n} jobs were deleted and the tracker is empty."}
