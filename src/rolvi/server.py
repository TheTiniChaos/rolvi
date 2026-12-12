"""MCP server: exposes the engine as tools, prompts and a resource.

Run: rolvi   (stdio, for Claude Desktop / Claude Code / Cursor / VS Code / Gemini CLI)
"""

import functools
import json
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, Field, field_validator

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import config as C
from . import db, engine, export, tracker
from . import settings as S

mcp = MCPServer(
    name="rolvi",
    instructions=(
        "Compare job offers with public data. Use compare_offers for a full side by side. "
        "Only call visa_filings or layoff_history when the user asks about visas or layoffs. "
        "Never score or rate companies. Always say numbers are estimates and list the sources returned. "
        "If custom_values is not 'none', tell the user which values differ from the defaults. "
        "After a comparison, offer export_comparison (md or csv). "
        "Tracker: when the user applies to a job (often while tailoring a resume), call "
        "log_application with fields from the job post and follow the next_step it returns. "
        "Never invent a posted salary. "
        "If a result has data_warning, say it to the user before any numbers. "
        "Empty (null) values mean unknown: say 'not calculated' or 'not found', never 0. "
        "After saving a file, tell the user the full saved_to path. "
        "If market pay is marked LOW DATA, say it is based on very few records. "
        "Jobs outside the US: show salary and costs in their own currency; taxes and visa data are US only. "
        "Reports are sorted by status (Offer first), then salary. "
        "Taxes: show one overall tax number (total_tax); it includes city and county taxes for the big ones "
        "(NYC, Yonkers, Philadelphia, 6 Ohio cities, Detroit, KC, St. Louis, every MD and IN county). "
        "Job notes: add one with add_note when the user asks. Only if preferences notes_by is 'ai' may you "
        "also add a short factual note on your own (by='ai'), never a score or a rating. "
        f"{C.DISCLAIMER}"
    ),
)

_last_comparison: dict | None = None

# Fixed choices show as dropdowns in apps that support it, and keep AI input valid.
Format = Literal["md", "csv"]
State = Literal["AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL", "IN",
                "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH",
                "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT",
                "VT", "VA", "WA", "WV", "WI", "WY"]
WorkMode = Literal["not given", "onsite", "hybrid", "remote"]
Status = Literal["Saved", "Applied", "Screening", "Interview", "Offer", "Rejected", "Withdrawn"]
ReportMode = Literal["end_of_day", "per_job"]
NotesBy = Literal["me", "ai"]
SettingName = Literal[tuple(list(C.DEFAULTS) + list(C.PREFS))]
# Plain text box: numbers, lists or words, no JSON quotes needed.
TextValue = Annotated[str, BeforeValidator(lambda v: v if isinstance(v, str) else json.dumps(v))]


def _parse_value(text: str):
    """'0.05' -> 0.05, '[0.1, ...]' -> list, 'true' -> True, 'per_job' -> 'per_job'."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text.strip().strip('"')


def tool(fn):
    """Register a tool and turn input errors into clear messages the user can see."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            out = fn(*args, **kwargs)
        except ValueError as e:
            raise ToolError(str(e)) from e
        from . import datafetch
        if datafetch.status == "downloading" and isinstance(out, dict):
            out["data_status"] = ("Rolvi's real data is still downloading (first start). These answers may use "
                                  "DEMO data. Tell the user and suggest asking again in a minute.")
        return out
    return mcp.tool()(wrapper)


def _zip(z: str | int) -> str:
    z = str(z).strip()
    if not z.isdigit() or len(z) > 5:
        raise ValueError(f"'{z}' is not a 5 digit ZIP code")
    return z.zfill(5)


def _overrides(o: dict[str, Any] | str | None) -> dict | None:
    """Accept a dict, a JSON string, or empty (some apps send an empty box as '')."""
    if o is None or o == "" or o == {}:
        return None
    if isinstance(o, str):
        try:
            o = json.loads(o)
        except json.JSONDecodeError as e:
            raise ValueError('overrides must look like {"inflation": 0.04}') from e
    if not isinstance(o, dict):
        raise ValueError('overrides must look like {"inflation": 0.04}')
    return o


class Offer(BaseModel):
    company: str = Field(description="Company name")
    salary: float = Field(description="Yearly base salary in dollars")
    office_zip: str | int = Field(description="5 digit ZIP of the office")
    office_days: float | str | None = Field(
        None, description="Days in office per week as the post or user says: a number (3), a range ('2-3'), "
                          "0 for fully remote. Leave empty if not mentioned: Rolvi assumes 2 and shows the "
                          "tipping point from 2 to 5 days.")
    title: str | None = Field(None, description="Job title, used for market pay")
    raise_pct: float = Field(0.0, description="Optional yearly raise, e.g. 0.03 for 3%")
    other_income: float = Field(0.0, description="Optional other yearly income")

    @field_validator("office_zip")
    @classmethod
    def _clean_zip(cls, v):
        return _zip(v)


@tool
def compare_offers(
    offers: list[Offer],
    current_zip: str | int,
    years: int = C.DEFAULT_YEARS,
    household: int = 1,
    extras_monthly: float = 0.0,
    overrides: dict[str, Any] | str | None = None,
) -> dict:
    """Compare 2+ job offers side by side: take home pay, living costs, commute, moving,
    money left over per year, payback month for a move, and offer vs market pay.
    If an office is over 100 miles away, shows both 'move' and 'travel' plans.
    office_days_check: when office days are a range or unknown, money left over at each schedule and
    the tipping point where the better offer changes. Show its one line first, then its small table.
    extras_monthly = user's own extra monthly costs (gym, misc). Defaults: 1 person, 2 years.
    overrides = one-time setting changes for this call only, e.g. {"inflation": 0.04}
    (see show_settings for names)."""
    global _last_comparison
    with db.connect() as conn:
        result = engine.compare_offers(conn, [o.model_dump() for o in offers], _zip(current_zip),
                                       years, household, extras_monthly, _overrides(overrides))
    _last_comparison = result
    return result


@tool
def export_comparison(format: Format = "md", folder: str | None = None) -> dict:
    """Save the last comparison to a file. format: 'md' (Notepad, Obsidian, OneNote, Notion)
    or 'csv' (Excel, Google Sheets). Default folder: Documents/Rolvi."""
    if _last_comparison is None:
        raise ValueError("No comparison yet. Run compare_offers first.")
    return export.save(_last_comparison, format, folder)


@tool
def take_home(salary: float, state: State, other_income: float = 0.0,
              home_zip: str | int | None = None, office_zip: str | int | None = None,
              office_days: float | None = None,
              overrides: dict[str, Any] | str | None = None) -> dict:
    """Yearly and monthly pay after federal, state, local (city/county) and FICA taxes (single filer).
    Show the user total_tax (one overall number). Local taxes need home_zip; office_zip and office_days
    add the work-city tax (NYC, Philadelphia, Ohio cities, Detroit, KC, St. Louis, MD and IN counties).
    overrides = one-time setting changes, e.g. {"il_rate": 0.05}."""
    s, custom = S.resolve(_overrides(overrides))
    with db.connect() as conn:
        result = engine.take_home(salary, state, other_income, s, conn,
                                  _zip(home_zip) if home_zip else None,
                                  _zip(office_zip) if office_zip else None, office_days)
    result["custom_values"] = custom or "none (all defaults)"
    return result


@tool
def living_costs(zip_code: str | int, household: int = 1, extras_monthly: float = 0.0) -> dict:
    """Monthly rent, food, utilities, transport and healthcare for a ZIP code."""
    with db.connect() as conn:
        return engine.living_costs(conn, _zip(zip_code), household, extras_monthly)


@tool
def commute_cost(from_zip: str | int, to_zip: str | int, days_per_week: float) -> dict:
    """Yearly commute miles and cost by car for a number of office days per week."""
    with db.connect() as conn:
        return engine.commute_cost(conn, _zip(from_zip), _zip(to_zip), days_per_week)


@tool
def moving_cost(from_zip: str | int, to_zip: str | int, household: int = 1) -> dict:
    """Additional moving cost estimate: miles x avg cost per mile + transport + deposit."""
    with db.connect() as conn:
        return engine.moving_cost(conn, _zip(from_zip), _zip(to_zip), household)


@tool
def market_pay(title: str, state: str, city: str | None = None, zip_code: str | None = None) -> dict:
    """Market pay (25th, median, 75th percentile) for a job title. One number from the narrowest area
    with enough filings: the city (10+), else its metro area, else the state. `scope` says which."""
    with db.connect() as conn:
        return engine.market_pay(conn, title, state, city, _zip(zip_code) if zip_code else None)


@tool
def visa_filings(company: str) -> dict:
    """H-1B sponsorship facts for a company by fiscal year (USCIS): approvals and denials.
    US only. Only use when the user asks about visas or sponsorship. No company score."""
    with db.connect() as conn:
        return engine.visa_filings(conn, company)


@tool
def layoff_history(company: str) -> dict:
    """Layoff (WARN notice) history for a company: date, workers, location.
    Only use when the user asks about layoffs. No company score."""
    with db.connect() as conn:
        return engine.layoff_history(conn, company)


@tool
def show_settings() -> list[dict]:
    """List every value the user can change: current value, default, source link."""
    return S.describe()


@tool
def update_setting(setting: SettingName, value: TextValue) -> dict:
    """Save a new value for a setting (used from now on). Type plain text, no quotes:
    rates as decimals (0.05 = 5%), federal_rates as a list of 7 rates, true/false, per_job.
    For preferences, set_preferences is easier."""
    parsed = _parse_value(value)
    S.save(setting, parsed)
    return {"saved": setting, "value": S.load_saved().get(setting), "all_saved_changes": S.load_saved()}


@tool
def set_preferences(report_mode: ReportMode | None = None, home_zip: str | int | None = None,
                    track_visa: bool | None = None, track_layoffs: bool | None = None,
                    notes_by: NotesBy | None = None) -> dict:
    """Set tracker preferences. Only the ones given are changed.
    report_mode: end_of_day (report when asked) or per_job (report after each job).
    notes_by: me (AI adds job notes only when asked) or ai (AI may add short notes itself)."""
    changed = {}
    for key, val in (("report_mode", report_mode), ("home_zip", home_zip),
                     ("track_visa", track_visa), ("track_layoffs", track_layoffs), ("notes_by", notes_by)):
        if val is not None and val != "":
            S.save(key, val)
            changed[key] = S.load_saved()[key]
    if not changed:
        raise ValueError("Nothing to change. Give report_mode, home_zip, track_visa, track_layoffs or notes_by.")
    return {"changed": changed, "preferences": S.prefs()}


@tool
def reset_settings(setting: SettingName | None = None) -> dict:
    """Reset one setting (or all if none given) back to the default."""
    return {"reset": setting or "all", "remaining_saved_changes": S.reset(setting)}


# ---------- application tracker ----------

@tool
def log_application(
    company: str,
    title: str | None = None,
    office_zip: str | int | None = None,
    work_mode: WorkMode = "not given",
    office_days: float | str | None = None,
    posted_min: float | None = None,
    posted_max: float | None = None,
    link: str | None = None,
    date_applied: str | None = None,
    status: Status = "Applied",
    notes: str | None = None,
    home_zip: str | int | None = None,
    city: str | None = None,
    country: str | None = None,
    currency: str | None = None,
    monthly_costs: float | None = None,
) -> dict:
    """Log a job the user applied to. US jobs (office_zip, or no country): full money math (take
    home, living costs, commute or move, left over year 1, market pay). Jobs outside the US: give
    city + country (e.g. 'Bengaluru', 'India'); tracker plus a country cost-of-living estimate in
    local currency, no taxes. currency: only if the post uses a different one. monthly_costs: the
    user's own monthly living costs (overrides the estimate). posted_min/max: ONLY the salary
    written in the post, in its currency; leave empty if not listed (never guess).
    office_days: as the post says (3, or a range like '2-3'); leave empty if not mentioned (assumed 2).
    Status: Saved, Applied, Screening, Interview, Offer, Rejected, Withdrawn. Follow next_step."""
    with db.connect() as conn:
        return tracker.log_application(
            conn, company, title, _zip(office_zip) if office_zip not in (None, "") else None,
            None if work_mode == "not given" else work_mode, office_days, posted_min, posted_max, link, date_applied, status, notes,
            _zip(home_zip) if home_zip not in (None, "") else None, city, country, currency,
            monthly_costs)


@tool
def update_application(app_id: int, status: Status | None = None, notes: str | None = None,
                       posted_min: float | None = None, posted_max: float | None = None,
                       link: str | None = None) -> dict:
    """Update a logged job: status (Saved, Applied, Screening, Interview, Offer, Rejected, Withdrawn),
    link, or posted pay if the user learns it later. notes: added as a new dated note (never replaces)."""
    with db.connect() as conn:
        return tracker.update_application(conn, app_id, status, notes, posted_min, posted_max, link)


@tool
def add_note(app_id: int, text: str, by: NotesBy = "me") -> dict:
    """Add a dated note to a logged job: contacts, referrals, recruiter calls, follow ups, fit notes.
    Notes are only added, never overwritten. by='ai' only when you add a note on your own (allowed
    only if preferences notes_by is 'ai'); such notes start with 'AI:'."""
    if by == "ai" and S.prefs().get("notes_by", "me") != "ai":
        raise ValueError("notes_by is 'me': add notes only when the user asks (use by='me').")
    with db.connect() as conn:
        return tracker.add_note(conn, app_id, text, by)


@tool
def list_applications(status: Status | None = None, date_from: str | None = None,
                      date_to: str | None = None) -> dict:
    """List logged jobs, newest first. Filter by status or dates (YYYY-MM-DD)."""
    with db.connect() as conn:
        return tracker.list_applications(conn, status, date_from, date_to)


@tool
def daily_report(date: str | None = None, export_format: Format | None = None,
                 folder: str | None = None, include_notes: bool = True) -> dict:
    """Report of all jobs logged on a day (default today), sorted by money left in year 1.
    export_format 'md' or 'csv' also saves it (default folder Documents/Rolvi).
    include_notes=false leaves job notes (and contacts' names) out of the saved file, for sharing."""
    with db.connect() as conn:
        rep = tracker.daily_report(conn, date)
        if export_format:
            rep["export"] = tracker.export_daily(conn, date, export_format, folder, include_notes)
        return rep


@tool
def export_applications(format: Format = "csv", folder: str | None = None, include_notes: bool = True) -> dict:
    """Save the full tracker (every logged job, every column) as csv (Excel, Tableau) or md.
    include_notes=false leaves job notes (and contacts' names) out, for sharing."""
    with db.connect() as conn:
        return tracker.export_all(conn, format, folder, include_notes)


@tool
def clear_applications(confirm: bool = False) -> dict:
    """Delete ALL logged jobs (start fresh). First call without confirm shows the count; only call
    with confirm=true after the user clearly says yes. Cannot be undone."""
    with db.connect() as conn:
        return tracker.clear_applications(conn, confirm)


@tool
def update_data() -> dict:
    """Download the newest Rolvi data now (it also updates by itself once a week).
    Use when the user asks to update or refresh the data."""
    from . import datafetch
    result = datafetch.ensure(force=True)
    with db.connect() as conn:       # loads the new files if there are any
        version = db.data_version(conn)
    msg = {"updated": "New data downloaded and loaded.",
           "up to date": "Already on the newest data.",
           "local": "This copy uses its own data folder, so nothing was downloaded.",
           "offline": "Could not reach the download site. Still using the data you have.",
           "failed": "Could not download data. Answers use DEMO data until a download works."}[result]
    return {"result": result, "data_version": version, "message": msg}


@mcp.resource("data://sources")
def sources() -> str:
    """Data sources and current data version."""
    with db.connect() as conn:
        version = db.data_version(conn)
    lines = [f"Data version: {version}"]
    lines += [f"- {name}: {url}" for name, url in C.SOURCES.values()]
    if version == "sample":
        lines.append("NOTE: running on SAMPLE demo data (rent, prices, wages, visa, layoffs are not real).")
    return "\n".join(lines)


@mcp.prompt()
def compare_my_offers() -> str:
    """Guide the user through comparing offers."""
    return (
        "Help me compare job offers. Ask me for: each offer's company, title, salary, office ZIP "
        "and office days per week; my current ZIP. Optional: household size, yearly raise, other "
        "income, extra monthly costs, years to compare, any values to change. Then call "
        "compare_offers and show a side by side table, money left each year, payback month, the "
        "bottom line and the sources. Then offer to export it."
    )


@mcp.prompt()
def log_this_job(job_post: str) -> str:
    """Log a job from a pasted job post (use while tailoring a resume)."""
    return (
        "Read this job post. Pull out: company, title, office ZIP (or city), work mode (onsite, "
        "hybrid with days per week, or remote), salary range ONLY if written in the post, and the "
        "link if present. Call log_application with those fields; leave posted_min/posted_max "
        "empty if no salary is written. Then follow the next_step in the reply.\n\nJob post:\n"
        + job_post
    )


@mcp.prompt()
def todays_report() -> str:
    """End of day report of today's applications."""
    return (
        "Call daily_report for today. Show a table: company, title, where, mode, pay (say posted or "
        "market estimate), money left year 1, status. Point out jobs with no posted pay. Then ask "
        "if I want it saved as md or csv."
    )


@mcp.prompt()
def negotiation_email(company: str, title: str, offer: float, state: str) -> str:
    """Draft a salary negotiation email using market pay data."""
    return (
        f"Call market_pay for '{title}' in {state}. Then draft a short, polite email to {company} "
        f"asking to raise my ${offer:,.0f} offer, citing the market median and range. "
        "Plain language, no pressure tactics."
    )


def main() -> None:
    import sys
    from . import datafetch
    if sys.argv[1:2] == ["download-data"]:
        result = datafetch.ensure(force=True)
        print(f"data: {result} ({db.data_dir()})")
        sys.exit(0 if result in ("updated", "up to date", "local") else 1)
    datafetch.ensure_in_background()   # first run downloads the data; then a quick weekly check
    mcp.run()


if __name__ == "__main__":
    main()
