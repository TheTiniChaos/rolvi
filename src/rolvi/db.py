"""SQLite storage. Creates the database on first run.

Real data: if the package has data/manifest.json with built tables (from scripts/build_data.py),
those tables are loaded. Otherwise the tool runs on SAMPLE demo data so it works out of the box.
State taxes are real in both modes.
"""

import csv
import gzip
import json
import os
import sqlite3
import statistics
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS zips (
    zip TEXT PRIMARY KEY, city TEXT, state TEXT, metro TEXT, lat REAL, lon REAL);
CREATE TABLE IF NOT EXISTS rents (
    zip TEXT, bedrooms INTEGER, monthly_rent REAL, source TEXT, as_of TEXT,
    PRIMARY KEY (zip, bedrooms));
CREATE TABLE IF NOT EXISTS price_parity (
    metro TEXT PRIMARY KEY, index_value REAL, source TEXT, as_of TEXT);
CREATE TABLE IF NOT EXISTS national_costs (
    category TEXT PRIMARY KEY, monthly_single REAL, source TEXT, as_of TEXT);
CREATE TABLE IF NOT EXISTS wages (
    employer TEXT, title TEXT, city TEXT, state TEXT, annual_wage REAL,
    year INTEGER, case_status TEXT, source TEXT);
CREATE TABLE IF NOT EXISTS layoffs (
    employer TEXT, state TEXT, city TEXT, notice_date TEXT, workers INTEGER, source TEXT);
CREATE TABLE IF NOT EXISTS visa_sponsors (
    employer TEXT, state TEXT, fiscal_year INTEGER, tax_id4 TEXT,
    initial_approvals INTEGER, initial_denials INTEGER,
    continuing_approvals INTEGER, continuing_denials INTEGER, source TEXT);
CREATE TABLE IF NOT EXISTS countries (
    code TEXT PRIMARY KEY, name TEXT, currency TEXT, price_level REAL, source TEXT, as_of TEXT);
CREATE TABLE IF NOT EXISTS fx_rates (
    currency TEXT PRIMARY KEY, per_usd REAL, source TEXT, as_of TEXT);
CREATE TABLE IF NOT EXISTS state_tax (
    state TEXT, tax_type TEXT, std_deduction REAL, exemption REAL, floor REAL, rate REAL,
    tax_year INTEGER, notes TEXT, source TEXT);
CREATE TABLE IF NOT EXISTS market_pay_recent (
    title_norm TEXT, state TEXT, city TEXT, records INTEGER, p25 REAL, median REAL, p75 REAL,
    from_year INTEGER, to_year INTEGER, source TEXT);
CREATE TABLE IF NOT EXISTS local_tax (
    place TEXT, state TEXT, match_by TEXT, match TEXT, base TEXT, floor REAL, resident_rate REAL,
    nonresident_rate REAL, credit_limit REAL, exemption REAL, whole_bracket INTEGER, work_share TEXT,
    tax_year INTEGER, notes TEXT, source TEXT);
CREATE TABLE IF NOT EXISTS market_pay_metro (
    title_norm TEXT, cbsa_code TEXT, cbsa_title TEXT, records INTEGER, p25 REAL, median REAL, p75 REAL,
    from_year INTEGER, to_year INTEGER, source TEXT);
CREATE TABLE IF NOT EXISTS metros (
    cbsa_code TEXT, cbsa_title TEXT, area_type TEXT, county_fips TEXT, county TEXT, state TEXT);
CREATE TABLE IF NOT EXISTS market_pay_history (
    title_norm TEXT, state TEXT, city TEXT, year INTEGER, records INTEGER, p25 REAL, median REAL, p75 REAL);
CREATE TABLE IF NOT EXISTS layoffs_yearly (
    employer TEXT, employer_norm TEXT, state TEXT, year INTEGER, notices INTEGER, workers INTEGER,
    last_notice_date TEXT, source TEXT);
CREATE TABLE IF NOT EXISTS layoff_coverage (
    state TEXT PRIMARY KEY, notices INTEGER, dated_notices INTEGER, first_year INTEGER, last_year INTEGER);
CREATE INDEX IF NOT EXISTS idx_visa_employer ON visa_sponsors(employer);
CREATE INDEX IF NOT EXISTS idx_market_recent ON market_pay_recent(title_norm, state, city);
CREATE INDEX IF NOT EXISTS idx_market_metro ON market_pay_metro(title_norm, cbsa_code);
CREATE INDEX IF NOT EXISTS idx_metros_county ON metros(county_fips);
CREATE INDEX IF NOT EXISTS idx_layoffs_yearly ON layoffs_yearly(employer);
CREATE INDEX IF NOT EXISTS idx_state_tax ON state_tax(state);
CREATE INDEX IF NOT EXISTS idx_local_tax ON local_tax(state);
CREATE INDEX IF NOT EXISTS idx_wages_title ON wages(title, state);
CREATE INDEX IF NOT EXISTS idx_wages_employer ON wages(employer);
CREATE INDEX IF NOT EXISTS idx_layoffs_employer ON layoffs(employer);
"""

S = "SAMPLE"  # source tag for fake demo rows
SAMPLE_VERSION = "4"  # bump when demo data changes
ASOF = "sample"

SAMPLE_ZIPS = [
    ("50010", "Ames", "IA", "Ames, IA", 42.030, -93.620),
    ("50011", "Ames (ISU)", "IA", "Ames, IA", 42.026, -93.648),
    ("50014", "Ames", "IA", "Ames, IA", 42.040, -93.670),
    ("50309", "Des Moines", "IA", "Des Moines, IA", 41.586, -93.624),
    ("50266", "West Des Moines", "IA", "Des Moines, IA", 41.567, -93.800),
    ("52240", "Iowa City", "IA", "Iowa City, IA", 41.660, -91.530),
    ("52242", "Iowa City (UI)", "IA", "Iowa City, IA", 41.663, -91.546),
    ("52246", "Iowa City", "IA", "Iowa City, IA", 41.650, -91.570),
    ("52401", "Cedar Rapids", "IA", "Cedar Rapids, IA", 41.980, -91.660),
    ("60601", "Chicago", "IL", "Chicago, IL", 41.886, -87.620),
    ("60540", "Naperville", "IL", "Chicago, IL", 41.760, -88.150),
    ("61602", "Peoria", "IL", "Peoria, IL", 40.690, -89.590),
    ("62701", "Springfield", "IL", "Springfield, IL", 39.800, -89.650),
]

SAMPLE_RENTS = {  # zip: (1br, 2br, 3br)
    "50010": (900, 1100, 1450), "50011": (950, 1150, 1500), "50014": (950, 1150, 1500),
    "52242": (1050, 1300, 1700), "52246": (1000, 1250, 1650), "50309": (1000, 1250, 1650),
    "50266": (1100, 1350, 1750), "52240": (1000, 1250, 1650),
    "52401": (850, 1050, 1400), "60601": (1700, 2050, 2600),
    "60540": (1550, 1850, 2400), "61602": (800, 1000, 1350),
    "62701": (800, 1000, 1300),
}

SAMPLE_PARITY = {
    "Ames, IA": 0.92, "Des Moines, IA": 0.93, "Iowa City, IA": 0.94,
    "Cedar Rapids, IA": 0.90, "Chicago, IL": 1.05, "Peoria, IL": 0.89,
    "Springfield, IL": 0.89,
}

SAMPLE_NATIONAL = {"food": 420, "utilities": 210, "transport": 380, "healthcare": 420}
US_AVG_RENT_1BR = 1400  # SAMPLE: baseline rent for country estimates outside the US

# USCIS H-1B Employer Data Hub shape: one row per employer, state, fiscal year.
SAMPLE_VISA = [
    # employer, state, fy, tax_id4, init_appr, init_den, cont_appr, cont_den
    ("Sample Corp A", "IA", 2025, "1111", 1, 0, 1, 0),
    ("Sample Corp A", "IA", 2024, "1111", 1, 0, 0, 0),
    ("Sample Corp B", "IL", 2025, "2222", 2, 0, 0, 0),
    ("Sample Corp B", "IL", 2024, "2222", 1, 0, 0, 0),
    ("Sample Insurance Co", "IA", 2025, "3333", 1, 0, 0, 0),
    ("Sample Insurance Co", "IA", 2024, "3333", 0, 0, 1, 0),
    ("Sample Consulting", "IL", 2025, "4444", 1, 0, 0, 0),
    ("Sample Consulting", "IL", 2024, "4444", 1, 0, 0, 0),
    ("Sample Bank", "IA", 2025, "5555", 0, 1, 0, 0),
    ("Sample Retail", "IL", 2025, "6666", 0, 1, 0, 0),
]

# code, name, currency, price level vs US (US = 1.0). SAMPLE values, World Bank later.
SAMPLE_COUNTRIES = [
    ("US", "United States", "USD", 1.00),
    ("IN", "India", "INR", 0.25),
    ("GB", "United Kingdom", "GBP", 0.85),
    ("CA", "Canada", "CAD", 0.83),
    ("DE", "Germany", "EUR", 0.80),
]

# units of currency per 1 USD. SAMPLE values, European Central Bank later.
SAMPLE_FX = {"USD": 1.0, "INR": 84.0, "GBP": 0.79, "CAD": 1.37, "EUR": 0.92}

SAMPLE_WAGES = [
    # employer, title, city, state, wage, year, status
    ("Sample Corp A", "Business Analyst", "Des Moines", "IA", 72000, 2025, "Certified"),
    ("Sample Corp A", "Business Analyst", "Des Moines", "IA", 76000, 2025, "Certified"),
    ("Sample Corp A", "Data Analyst", "Des Moines", "IA", 70000, 2024, "Certified"),
    ("Sample Insurance Co", "Business Analyst", "West Des Moines", "IA", 78000, 2025, "Certified"),
    ("Sample Insurance Co", "Business Analyst", "Des Moines", "IA", 81000, 2024, "Certified"),
    ("Sample Bank", "Business Analyst", "Des Moines", "IA", 69000, 2025, "Withdrawn"),
    ("Sample Corp B", "Business Analyst", "Chicago", "IL", 85000, 2025, "Certified"),
    ("Sample Corp B", "Business Analyst", "Chicago", "IL", 90000, 2025, "Certified"),
    ("Sample Corp B", "Data Analyst", "Chicago", "IL", 82000, 2024, "Certified"),
    ("Sample Consulting", "Business Analyst", "Chicago", "IL", 95000, 2025, "Certified"),
    ("Sample Consulting", "Business Analyst", "Naperville", "IL", 88000, 2024, "Certified"),
    ("Sample Retail", "Business Analyst", "Chicago", "IL", 80000, 2025, "Denied"),
]

SAMPLE_LAYOFFS = [
    ("Sample Corp B", "IL", "Chicago", "2025-06-15", 120),
    ("Sample Corp B", "IL", "Chicago", "2024-11-02", 45),
    ("Sample Retail", "IL", "Peoria", "2025-02-20", 80),
]


def db_path() -> Path:
    env = os.environ.get("ROLVI_DB")
    if env:
        return Path(env)
    from .settings import home_dir
    return home_dir() / "rolvi.db"


def data_dir() -> Path:
    """Folder with the built data: ROLVI_DATA, else the package folder (dev copy),
    else ~/.rolvi/data (downloaded from the public repo's Release)."""
    from . import datafetch
    env = os.environ.get("ROLVI_DATA")
    if env:
        return Path(env)
    pkg = datafetch.package_data()
    return pkg if (pkg / "manifest.json").exists() else datafetch.download_dir()


def manifest() -> dict | None:
    f = data_dir() / "manifest.json"
    return json.loads(f.read_text()) if f.exists() else None


# Tables that can come from the data build: file name -> (sqlite table, renames, fixed values)
REAL_TABLES = {
    "zips": ("zips", {}, {}),
    "rents": ("rents", {}, {}),
    "price_parity": ("price_parity", {"area": "metro"}, {}),
    "national_costs": ("national_costs", {}, {}),
    "visa_sponsors": ("visa_sponsors", {}, {"source": "USCIS"}),
    "market_pay_recent": ("market_pay_recent", {}, {"source": "DOL LCA"}),
    "market_pay_history": ("market_pay_history", {}, {}),
    "market_pay_metro": ("market_pay_metro", {}, {"source": "DOL LCA"}),
    "metros": ("metros", {}, {}),
    "layoffs_yearly": ("layoffs_yearly", {}, {"source": "WARN"}),
    "layoff_coverage": ("layoff_coverage", {}, {}),
    "countries": ("countries", {"year": "as_of"}, {"source": "World Bank"}),
    "fx_rates": ("fx_rates", {}, {"source": "ECB"}),
    "state_tax": ("state_tax", {}, {}),
    "local_tax": ("local_tax", {}, {}),
}
DATA_TABLES = ["zips", "rents", "price_parity", "national_costs", "wages", "layoffs", "visa_sponsors",
               "market_pay_recent", "market_pay_history", "market_pay_metro", "metros", "layoffs_yearly", "layoff_coverage", "countries",
               "fx_rates"]


def _migrate(conn) -> None:
    have = {r[1] for r in conn.execute("PRAGMA table_info(zips)")}
    if "county_fips" not in have:
        conn.execute("ALTER TABLE zips ADD COLUMN county_fips TEXT")


class Conn(sqlite3.Connection):
    """Like sqlite3's connection, but `with db.connect() as conn:` also closes it at the end
    (plain sqlite3 only commits, which leaves files open)."""

    def __exit__(self, exc_type, exc, tb):
        try:
            return super().__exit__(exc_type, exc, tb)
        finally:
            self.close()


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, factory=Conn)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    _migrate(conn)
    m = manifest()
    real = bool(m and "zips" in m.get("tables", {}))
    if real:
        if _meta(conn, "real_built_at") != m["built_at"]:
            load_real(conn, m)
    else:
        if _meta(conn, "sample_version") != SAMPLE_VERSION or data_version(conn) != "sample":
            load_sample(conn)
    # Taxes work in every mode: from the data if it has them, else the copy inside the code
    for name, builtin in BUILTIN.items():
        if m and name in m["tables"]:
            if real:
                continue                      # load_real already loaded it
            key, path = m["built_at"], None
        else:
            key, path = f"builtin-{builtin.stat().st_mtime_ns}", builtin
        if _meta(conn, f"{name}_built_at") != key:
            _load_file(conn, name, m or {}, path)
            _set_meta(conn, f"{name}_built_at", key)
            conn.commit()
    return conn


def _meta(conn, key):
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else None


def _set_meta(conn, key, value):
    conn.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, value))


BUILTIN_STATE_TAX = Path(__file__).resolve().parent / "builtin" / "state_tax.csv.gz"
BUILTIN = {"state_tax": BUILTIN_STATE_TAX,
           "local_tax": Path(__file__).resolve().parent / "builtin" / "local_tax.csv.gz"}


def _load_file(conn, name: str, m: dict, path: Path | None = None) -> int:
    """Replace one SQLite table with the rows of data/<name>.csv.gz. Empty cells become NULL."""
    table, renames, fixed = REAL_TABLES[name]
    path = path or data_dir() / f"{name}.csv.gz"
    if not path.exists():
        return 0
    target = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
    conn.execute(f"DELETE FROM {table}")
    with gzip.open(path, "rt", encoding="utf-8") as f:
        reader = csv.reader(f)
        header = [renames.get(h, h) for h in next(reader)]
        keep = [(i, h) for i, h in enumerate(header) if h in target]
        extra = {k: v for k, v in fixed.items() if k in target and k not in header}
        if "as_of" in target and "as_of" not in header:
            extra.setdefault("as_of", m.get("built_at"))
        cols = [h for _, h in keep] + list(extra)
        sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
        batch, n = [], 0
        for row in reader:
            batch.append([row[i] if row[i] != "" else None for i, _ in keep] + list(extra.values()))
            if len(batch) >= 20000:
                conn.executemany(sql, batch)
                n += len(batch)
                batch = []
        if batch:
            conn.executemany(sql, batch)
            n += len(batch)
    return n


def load_real(conn, m: dict) -> None:
    """Load every built table. Tables the build could not make stay empty (never mixed with demo data)."""
    for t in DATA_TABLES:
        conn.execute(f"DELETE FROM {t}")
    for name in REAL_TABLES:
        if name in m["tables"]:
            _load_file(conn, name, m)
    _set_meta(conn, "data_version", m["built_at"])
    _set_meta(conn, "real_built_at", m["built_at"])
    conn.commit()


def _sample_market(conn) -> None:
    """Squeeze SAMPLE_WAGES into market_pay_recent, the same way the real build does."""
    from .engine import normalize_title
    groups: dict = {}
    for emp, title, city, state, wage, year, status in SAMPLE_WAGES:
        if status != "Certified":
            continue
        t = normalize_title(title)
        for key in ((t, state, city), (t, state, "")):
            groups.setdefault(key, []).append((wage, year))
    for (t, state, city), vals in groups.items():
        w = sorted(v for v, _ in vals)
        q = statistics.quantiles(w, n=4) if len(w) >= 2 else [w[0]] * 3
        conn.execute("INSERT INTO market_pay_recent VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (t, state, city, len(w), round(q[0]), round(statistics.median(w)), round(q[2]),
                      min(y for _, y in vals), max(y for _, y in vals), S))


def load_sample(conn: sqlite3.Connection) -> None:
    for t in DATA_TABLES:
        conn.execute(f"DELETE FROM {t}")
    conn.executemany("INSERT INTO zips (zip, city, state, metro, lat, lon) VALUES (?,?,?,?,?,?)", SAMPLE_ZIPS)
    for z, rents in SAMPLE_RENTS.items():
        for br, r in zip((1, 2, 3), rents):
            conn.execute("INSERT INTO rents VALUES (?,?,?,?,?)", (z, br, r, S, ASOF))
    for m, v in SAMPLE_PARITY.items():
        conn.execute("INSERT INTO price_parity VALUES (?,?,?,?)", (m, v, S, ASOF))
    for c, v in SAMPLE_NATIONAL.items():
        conn.execute("INSERT INTO national_costs VALUES (?,?,?,?)", (c, v, S, ASOF))
    conn.execute("INSERT INTO national_costs VALUES ('rent_us_avg',?,?,?)", (US_AVG_RENT_1BR, S, ASOF))
    conn.executemany("INSERT INTO visa_sponsors VALUES (?,?,?,?,?,?,?,?,'SAMPLE')", SAMPLE_VISA)
    _sample_market(conn)
    yearly: dict = {}
    for emp, state, city, day, workers in SAMPLE_LAYOFFS:
        k = (emp, state, int(day[:4]))
        n, w, last = yearly.get(k, (0, 0, ""))
        yearly[k] = (n + 1, w + workers, max(last, day))
    for (emp, state, year), (n, w, last) in yearly.items():
        conn.execute("INSERT INTO layoffs_yearly VALUES (?,?,?,?,?,?,?,?)",
                     (emp, emp.upper(), state, year, n, w, last, S))
    for code, name, cur, pl in SAMPLE_COUNTRIES:
        conn.execute("INSERT INTO countries VALUES (?,?,?,?,?,?)", (code, name, cur, pl, S, ASOF))
    for cur, rate in SAMPLE_FX.items():
        conn.execute("INSERT INTO fx_rates VALUES (?,?,?,?)", (cur, rate, S, ASOF))
    _set_meta(conn, "data_version", "sample")
    _set_meta(conn, "sample_version", SAMPLE_VERSION)
    conn.execute("DELETE FROM meta WHERE key IN ('real_built_at', 'state_tax_built_at', 'local_tax_built_at')")
    conn.commit()


def data_version(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT value FROM meta WHERE key='data_version'").fetchone()
    return row["value"] if row else "unknown"
