"""The money math. Pure functions, no MCP here, so it is easy to test.

Every function takes `s` = resolved settings (see settings.resolve). If None, saved settings are used.
"""

import difflib
import math
import re
import sqlite3
import statistics

from . import config as C
from . import settings as S


def _s(s):
    return s if s is not None else S.resolve()[0]


def _data_source(source_tag: str, *real_keys: str) -> list[dict]:
    return [C.SAMPLE_SOURCE] if source_tag == "SAMPLE" else C.src(*real_keys)


# ---------- taxes ----------

def federal_tax(taxable: float, rates: list[float]) -> float:
    tax, lower = 0.0, 0.0
    for upper, rate in zip(C.FEDERAL_BRACKET_LIMITS, rates):
        if taxable <= lower:
            break
        tax += (min(taxable, upper) - lower) * rate
        lower = upper
    return tax


def state_income_tax(conn, state: str, gross: float, s: dict) -> tuple[float, str]:
    """State tax for a single filer from the state_tax table. Returns (tax, notes)."""
    rows = conn.execute("SELECT * FROM state_tax WHERE state=? ORDER BY floor", (state,)).fetchall()
    if not rows:
        raise ValueError(f"'{state}' is not a US state we have tax data for (use the 2 letter code, e.g. IA).")
    first = rows[0]
    if first["tax_type"] == "none":
        return 0.0, first["notes"] or ""
    std, exemption = first["std_deduction"] or 0, first["exemption"] or 0
    brackets = [(r["floor"], r["rate"]) for r in rows]
    if state == "IL":  # user can change these in settings
        exemption, brackets = s["il_exemption"], [(0, s["il_rate"])]
    elif state == "IA":
        brackets = [(0, s["ia_rate"])]
    taxable = max(gross - std - exemption, 0)
    tax = 0.0
    for i, (floor, rate) in enumerate(brackets):
        top = brackets[i + 1][0] if i + 1 < len(brackets) else float("inf")
        if taxable > floor:
            tax += (min(taxable, top) - floor) * rate
    return tax, first["notes"] or ""


def take_home(salary: float, state: str, other_income: float = 0.0, s: dict | None = None,
              conn=None) -> dict:
    """Yearly pay after federal, state and FICA. Single filer, standard deduction. All 50 states + DC."""
    s = _s(s)
    if conn is None:
        from . import db
        with db.connect() as c:
            return take_home(salary, state, other_income, s, c)
    state = state.upper()
    gross = salary + other_income
    fed_taxable = max(gross - s["federal_standard_deduction"], 0)
    fed = federal_tax(fed_taxable, s["federal_rates"])
    ss = min(salary, C.SOCIAL_SECURITY_WAGE_BASE) * s["social_security_rate"]
    medicare = salary * s["medicare_rate"] + \
        max(salary - C.ADDITIONAL_MEDICARE_THRESHOLD, 0) * s.get("additional_medicare_rate", 0.009)
    st_tax, st_note = state_income_tax(conn, state, gross, s)
    total = fed + ss + medicare + st_tax
    net = gross - total
    notes = f"{C.TAX_YEAR} rules, single filer, standard deduction, taxed by home state. Local taxes not included."
    if st_note:
        notes += f" {state}: {st_note}."
    return {
        "gross": round(gross),
        "total_tax": round(total),
        "take_home_yearly": round(net),
        "take_home_monthly": round(net / 12),
        "effective_tax_rate": round(total / gross, 3) if gross else 0,
        "breakdown": {"federal": round(fed), "state": round(st_tax), "fica": round(ss + medicare)},
        "federal_tax": round(fed), "state_tax": round(st_tax), "fica": round(ss + medicare),
        "notes": notes,
        "sources": C.src("irs_tax", "state_tax", "ssa"),
    }


# ---------- places ----------

def zip_info(conn: sqlite3.Connection, z: str) -> dict:
    row = conn.execute("SELECT * FROM zips WHERE zip=?", (str(z).zfill(5),)).fetchone()
    if not row:
        mode = conn.execute("SELECT value FROM meta WHERE key='data_version'").fetchone()
        if mode and mode[0] == "sample":
            have = [r[0] for r in conn.execute("SELECT zip FROM zips ORDER BY zip")]
            raise ValueError(f"ZIP {z} is not in the data yet. Available ZIPs: {', '.join(have)}. "
                             "(Demo data has a few Iowa and Illinois ZIPs.)")
        raise ValueError(f"ZIP {z} was not found in US ZIP data. Check the number.")
    return dict(row)


def distance_miles(conn, zip_a: str, zip_b: str) -> float:
    """Road miles estimate: straight line between ZIP centers x road factor."""
    a, b = zip_info(conn, zip_a), zip_info(conn, zip_b)
    if a["zip"] == b["zip"]:
        return 0.0
    r = 3958.8
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    dp, dl = p2 - p1, math.radians(b["lon"] - a["lon"])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.asin(math.sqrt(h)) * C.ROAD_FACTOR, 1)


# ---------- costs ----------

def living_costs(conn, z: str, household: int = 1, extras_monthly: float = 0.0) -> dict:
    """Monthly living costs for a ZIP. Rent is ZIP level; the rest is national x metro price level."""
    info = zip_info(conn, z)
    br = C.bedrooms_for(household)
    rent = conn.execute(
        "SELECT monthly_rent, source FROM rents WHERE zip=? AND bedrooms=?", (info["zip"], br)
    ).fetchone()
    if not rent:
        raise ValueError(f"No rent data for ZIP {z}")
    par = (conn.execute("SELECT index_value FROM price_parity WHERE metro=?", (info["metro"],)).fetchone()
           or conn.execute("SELECT index_value FROM price_parity WHERE metro=?", (info["state"],)).fetchone())
    adj = par["index_value"] if par else 1.0
    estimate = conn.execute("SELECT count(*) FROM national_costs WHERE source='ESTIMATE'").fetchone()[0]
    hf = C.household_factor(household)
    out = {"rent": round(rent["monthly_rent"])}
    for row in conn.execute("SELECT category, monthly_single FROM national_costs WHERE category != 'rent_us_avg'"):
        out[row["category"]] = round(row["monthly_single"] * adj * hf)
    if extras_monthly:
        out["your_extras"] = round(extras_monthly)
    out["total_monthly"] = sum(out.values())
    return {
        "zip": info["zip"], "place": f"{info['city']}, {info['state']}",
        "household": household, "bedrooms": br, "price_level": adj,
        "monthly": out,
        "notes": ("Rent: ZIP level. Food, utilities, transport, healthcare: national average x local price "
                  "level" + (" (rough estimates; official sources pending)." if estimate else " (estimate).")),
        "sources": _data_source(rent["source"], "hud_rent", "bea_rpp", "usda_food", "bls_ce"),
    }


def commute_cost(conn, from_zip: str, to_zip: str, days_per_week: float, s: dict | None = None) -> dict:
    s = _s(s)
    miles = distance_miles(conn, from_zip, to_zip) or s["local_commute_miles"]  # same ZIP: local trip
    yearly_miles = miles * 2 * days_per_week * s["work_weeks"]
    return {
        "one_way_miles": miles,
        "yearly_miles": round(yearly_miles),
        "yearly_cost": round(yearly_miles * s["mileage_rate"]),
        "notes": f"Estimate: {s['work_weeks']:g} work weeks, ${s['mileage_rate']}/mile, car, ZIP center to ZIP center x {C.ROAD_FACTOR}.",
        "sources": C.src("irs_mileage", "census_zip", "estimate"),
    }


def moving_cost(conn, from_zip: str, to_zip: str, household: int = 1, s: dict | None = None) -> dict:
    s = _s(s)
    miles = distance_miles(conn, from_zip, to_zip)
    br = C.bedrooms_for(household)
    rent = conn.execute(
        "SELECT monthly_rent FROM rents WHERE zip=? AND bedrooms=?", (zip_info(conn, to_zip)["zip"], br)
    ).fetchone()
    deposit = rent["monthly_rent"] if rent else 0
    distance_cost = miles * s["move_cost_per_mile"]
    total = distance_cost + s["move_fixed_cost"] + deposit
    return {
        "miles": miles,
        "distance_cost": round(distance_cost),
        "fixed_cost": round(s["move_fixed_cost"]),
        "security_deposit": round(deposit),
        "total_estimate": round(total),
        "notes": "Additional moving cost (estimate): miles x avg cost per mile + fixed transport + 1 month deposit.",
        "sources": C.src("estimate", "census_zip"),
    }


# ---------- market and company facts ----------

_SUFFIX = re.compile(r"\b(llc|inc|corp|corporation|co|company|ltd|lp|llp|consulting|services)\b\.?", re.I)


def clean(text: str | None) -> str | None:
    """Collapse extra spaces: 'Sample  B ' -> 'Sample B'."""
    return " ".join(text.split()) if text else text


def _norm(name: str) -> str:
    return " ".join(_SUFFIX.sub("", name).lower().split())


# Common short forms -> full title used in the data. Ambiguous ones (PM) are left alone.
TITLE_ALIASES = {
    "ba": "business analyst", "bsa": "business systems analyst", "da": "data analyst",
    "ds": "data scientist", "de": "data engineer", "bi analyst": "business intelligence analyst",
    "qa analyst": "quality assurance analyst",
}
_LEVEL = re.compile(r"\b(sr|senior|jr|junior|principal|staff|associate|entry level|i{1,3}|iv|1|2|3)\b\.?", re.I)


def normalize_title(title: str | None) -> str | None:
    """'Sr. BA II' -> 'business analyst'. Level words are dropped, short forms expanded."""
    if not title:
        return title
    t = _LEVEL.sub(" ", title.lower().replace("&", " and "))
    words = re.sub(r"[^a-z ]", " ", t).split()
    rest = [w for w in words if w != "lead"]
    # "Lead Business Analyst" -> business analyst; "Lead BA" -> ba; but "Team Lead" stays a role
    if "lead" in words and (len(rest) >= 2 or (rest and rest[0] in TITLE_ALIASES)):
        words = rest
    t = " ".join(words)
    return TITLE_ALIASES.get(t, t)


def _all_employers(conn) -> set[str]:
    return {r[0] for r in conn.execute(
        "SELECT DISTINCT employer FROM visa_sponsors UNION SELECT DISTINCT employer FROM layoffs_yearly")}


def is_known_employer(conn, company: str) -> bool:
    """True if the name matches an employer in any of our data (visa or layoffs)."""
    key = _norm(company)
    return any(key and f" {key} " in f" {_norm(n)} " for n in _all_employers(conn))


def suggest_employers(conn, company: str, n: int = 2) -> list[str]:
    """Close spellings for 'did you mean'. Never suggests the same name back; close matches only."""
    full = " ".join(company.lower().split())
    key = _norm(company)
    by_full = {" ".join(x.lower().split()): x for x in _all_employers(conn) if _norm(x) != key}
    hits = difflib.get_close_matches(full, list(by_full), n=n, cutoff=0.8)
    return [by_full[h] for h in hits]


def _sources_from(rows, *real_keys):
    tags = {r["source"] for r in rows}
    return [C.SAMPLE_SOURCE] if tags == {"SAMPLE"} else C.src(*real_keys)


MIN_RECORDS = 3


def market_pay(conn, title: str, state: str, city: str | None = None) -> dict:
    """Market pay for the last 3 years of filings. Tries the full title, then its core (last 2 words).
    City level when it has 3+ cases, else state level."""
    full = normalize_title(title) or ""
    words = full.split()
    tries = [full] + ([" ".join(words[-2:])] if len(words) > 2 else [])
    st = state.upper()
    for t in tries:
        row = None
        if city:
            row = conn.execute("SELECT * FROM market_pay_recent WHERE title_norm=? AND state=? AND lower(city)=? "
                               "AND records >= ?", (t, st, city.lower(), MIN_RECORDS)).fetchone()
        scope = f"{city}, {st}" if row else st
        row = row or conn.execute("SELECT * FROM market_pay_recent WHERE title_norm=? AND state=? "
                                  "AND coalesce(city, '') = ''", (t, st)).fetchone()
        if row:
            low = row["records"] < MIN_RECORDS
            years = (f" ({row['from_year']}-{row['to_year']})" if row["from_year"] != row["to_year"]
                     else f" ({row['to_year']})")
            return {
                "title": title, "matched_as": t, "scope": scope, "records": row["records"],
                "p25": round(row["p25"]), "median": round(row["median"]), "p75": round(row["p75"]),
                "confidence": "low" if low else "ok", "years": years.strip(" ()"),
                "notes": (f"LOW DATA: only {row['records']} record(s), use with care. " if low else "")
                         + f"From DOL LCA filings{years}: sponsored jobs only, leans to larger employers.",
                "sources": [C.SAMPLE_SOURCE] if row["source"] == "SAMPLE" else C.src("dol_lca"),
            }
    return {"title": title, "matched_as": full, "scope": st, "records": 0,
            "notes": "No records found.", "sources": []}


def _match_employers(conn, table: str, company: str) -> list[str]:
    key = _norm(company)
    names = [r[0] for r in conn.execute(f"SELECT DISTINCT employer FROM {table}")]
    # whole words only: "sample b" matches "Sample Corp B", not "Sample Bank"
    return [n for n in names if key and f" {key} " in f" {_norm(n)} "]


def visa_filings(conn, company: str) -> dict:
    """H-1B sponsorship facts by fiscal year (USCIS shape): approvals and denials. No company score."""
    matched = _match_employers(conn, "visa_sponsors", company)
    if not matched:
        return {"company": company, "found": False, "matched_names": [], "by_year": None,
                "did_you_mean": [] if is_known_employer(conn, company) else suggest_employers(conn, company),
                "notes": "Company not found in H-1B sponsor data. This does NOT mean it never "
                         "sponsors: check the spelling or try another name form.", "sources": []}
    ph = ",".join("?" * len(matched))
    rows = conn.execute(
        f"SELECT fiscal_year, state, initial_approvals, initial_denials, continuing_approvals, "
        f"continuing_denials, source FROM visa_sponsors WHERE employer IN ({ph})", matched).fetchall()
    by_year: dict = {}
    for r in rows:
        y = by_year.setdefault(r["fiscal_year"], {"initial_approvals": 0, "continuing_approvals": 0,
                                                  "denials": 0, "states": set()})
        y["initial_approvals"] += r["initial_approvals"]
        y["continuing_approvals"] += r["continuing_approvals"]
        y["denials"] += r["initial_denials"] + r["continuing_denials"]
        y["states"].add(r["state"])
    years = [
        {"fiscal_year": fy, "approvals": d["initial_approvals"] + d["continuing_approvals"],
         "initial_approvals": d["initial_approvals"], "continuing_approvals": d["continuing_approvals"],
         "denials": d["denials"], "states": sorted(d["states"])}
        for fy, d in sorted(by_year.items(), reverse=True)
    ]
    return {"company": company, "found": True, "matched_names": matched, "by_year": years,
            "notes": "USCIS H-1B petition decisions by fiscal year (Oct to Sep). Initial = new hires, "
                     "continuing = extensions or transfers. Past sponsorship does not promise future "
                     "sponsorship. No company score.",
            "sources": _sources_from(rows, "uscis_h1b")}


def _layoff_coverage_note(conn) -> str:
    rows = conn.execute("SELECT state, dated_notices FROM layoff_coverage").fetchall()
    if not rows:
        return ""
    have = {r["state"] for r in rows}
    missing = sorted(s for s in C.US_STATES if s not in have)
    undated = sorted(r["state"] for r in rows if r["dated_notices"] == 0)
    note = f" Coverage: {len(have)} of 51 states."
    if missing:
        note += f" Not covered: {', '.join(missing)}."
    if undated:
        note += f" No dates published: {', '.join(undated)}."
    return note


def layoff_history(conn, company: str) -> dict:
    """WARN layoff notices per year. Not found = empty, never 0. No company score."""
    matched = _match_employers(conn, "layoffs_yearly", company)
    if not matched:
        base = {"company": company, "found": False, "matched_names": [], "by_year": None,
                "total_notices": None, "last_notice_date": None, "sources": C.src("warn")}
        if is_known_employer(conn, company):
            return {**base, "known_company": True, "did_you_mean": [],
                    "notes": "No WARN notices on file for this company. This does NOT prove zero layoffs: "
                             "small layoffs are not filed and some states publish little history."
                             + _layoff_coverage_note(conn)}
        return {**base, "did_you_mean": suggest_employers(conn, company),
                "notes": "No WARN notices found for this name. This does NOT mean zero layoffs: the name may "
                         "be spelled differently, small layoffs are not filed, and coverage varies by state."
                         + _layoff_coverage_note(conn)}
    ph = ",".join("?" * len(matched))
    rows = conn.execute(f"SELECT employer, state, year, notices, workers, last_notice_date, source "
                        f"FROM layoffs_yearly WHERE employer IN ({ph}) ORDER BY year DESC, state", matched).fetchall()
    workers = [r["workers"] for r in rows if r["workers"] is not None]
    return {
        "company": company, "found": True, "matched_names": matched,
        "by_year": [{k: r[k] for k in ("year", "state", "notices", "workers", "last_notice_date")} for r in rows],
        "total_notices": sum(r["notices"] for r in rows),
        "total_workers": sum(workers) if workers else None,
        "last_notice_date": max((r["last_notice_date"] for r in rows if r["last_notice_date"]), default=None),
        "notes": "From state WARN notices. Worker counts are empty when the notice did not give one. "
                 "year is empty when the state did not publish a date. Facts only, no company score."
                 + _layoff_coverage_note(conn),
        "sources": [C.SAMPLE_SOURCE] if rows[0]["source"] == "SAMPLE" else C.src("warn"),
    }


# ---------- compare ----------

def _scenarios(conn, offer: dict, current_zip: str, household: int, s: dict) -> list[dict]:
    dist = distance_miles(conn, current_zip, offer["office_zip"])
    days = offer.get("office_days", 5)
    if days == 0:   # fully remote: no commute and no reason to move, however far the office is
        return [{"plan": "remote", "home_zip": current_zip, "commute": 0, "move": 0}]
    if dist <= s["far_office_miles"]:
        return [{"plan": "stay", "home_zip": current_zip,
                 "commute": commute_cost(conn, current_zip, offer["office_zip"], days, s)["yearly_cost"],
                 "move": 0}]
    move = moving_cost(conn, current_zip, offer["office_zip"], household, s)["total_estimate"]
    local = round(s["local_commute_miles"] * 2 * days * s["work_weeks"] * s["mileage_rate"])
    travel = commute_cost(conn, current_zip, offer["office_zip"], days, s)["yearly_cost"]
    return [
        {"plan": "move", "home_zip": offer["office_zip"], "commute": local, "move": move},
        {"plan": "travel", "home_zip": current_zip, "commute": travel, "move": 0},
    ]


def compare_offers(conn, offers: list[dict], current_zip: str, years: int = C.DEFAULT_YEARS,
                   household: int = 1, extras_monthly: float = 0.0,
                   overrides: dict | None = None) -> dict:
    """Side by side money left over for each offer (and each plan when the office is far)."""
    s, custom = S.resolve(overrides)
    inflation = s["inflation"]
    rows, data_sample, states = [], False, set()
    for o in offers:
        office = zip_info(conn, o["office_zip"])
        mp = market_pay(conn, o["title"], office["state"], office["city"]) if o.get("title") else None
        for sc in _scenarios(conn, o, current_zip, household, s):
            home = zip_info(conn, sc["home_zip"])
            states.add(home["state"])
            lc = living_costs(conn, sc["home_zip"], household, extras_monthly)
            data_sample |= lc["sources"] == [C.SAMPLE_SOURCE]
            living = lc["monthly"]
            raise_pct = o.get("raise_pct", 0.0)
            other = o.get("other_income", 0.0)
            per_year, cum = [], 0
            for y in range(1, years + 1):
                salary = o["salary"] * (1 + raise_pct) ** (y - 1)
                th = take_home(salary, home["state"], other, s, conn)
                grow = (1 + inflation) ** (y - 1)
                cost = living["total_monthly"] * 12 * grow + sc["commute"] * grow
                move = sc["move"] if y == 1 else 0
                left = th["take_home_yearly"] - cost - move
                cum += left
                per_year.append({"year": y, "salary": round(salary), "take_home": th["take_home_yearly"],
                                 "living": round(living["total_monthly"] * 12 * grow),
                                 "commute": round(sc["commute"] * grow), "moving": round(move),
                                 "left_over": round(left), "cumulative": round(cum)})
            row = {
                "option": f"{o.get('company', 'Offer')} ({sc['plan']})",
                "company": o.get("company"), "plan": sc["plan"],
                "home": f"{home['city']}, {home['state']}",
                "salary": o["salary"], "living_monthly": living, "years": per_year,
            }
            if mp and mp.get("records"):
                row["market"] = {"median": mp["median"], "scope": mp["scope"], "records": mp["records"],
                                 "gap_pct": round((o["salary"] - mp["median"]) / mp["median"] * 100, 1)}
            rows.append(row)

    base = [r for r in rows if r["plan"] != "move"]
    best_base = max(base, key=lambda r: r["years"][0]["left_over"]) if base else None
    for r in rows:
        if r["plan"] != "move":
            continue
        if not best_base:
            r["payback"] = "No no-move option to compare against."
            continue
        y1 = r["years"][0]
        gain = (y1["left_over"] + y1["moving"] - best_base["years"][0]["left_over"]) / 12
        if gain <= 0:
            r["payback"] = f"Never pays back vs {best_base['option']} (leaves less each month)."
        else:
            r["payback"] = f"Move pays back in {math.ceil(y1['moving'] / gain)} months vs {best_base['option']}."

    best = max(rows, key=lambda r: r["years"][-1]["cumulative"])
    sources = C.src("irs_tax", "state_tax", "ssa", "irs_mileage", "bls_cpi", "geonames", "estimate")
    sources += [C.SAMPLE_SOURCE] if data_sample else C.src("hud_rent", "bea_rpp", "usda_food", "bls_ce", "dol_lca")
    return {
        "data_warning": ("These numbers use DEMO data (not real). Say so to the user before showing "
                         "any numbers.") if data_sample else None,
        "custom_values": custom or "none (all defaults)",
        "inputs": {"current_zip": current_zip, "years": years, "household": household,
                   "inflation": inflation, "extras_monthly": extras_monthly},
        "options": rows,
        "bottom_line": f"Most money left after {years} year(s): {best['option']} "
                       f"(${best['years'][-1]['cumulative']:,}).",
        "notes": C.DISCLAIMER + " Living costs grow with inflation; salary grows only by the raise you give.",
        "sources": sources,
    }
