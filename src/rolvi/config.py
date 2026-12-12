"""Default values and source links.

DEFAULTS can be changed by the user (see settings.py). Everything else is fixed.
Update DEFAULTS once a year (taxes, mileage).
"""

TAX_YEAR = 2027   # federal rules; each state row says its own year

SOURCES = {
    "irs_tax": ("IRS 2027 tax brackets and standard deduction",
                "https://www.irs.gov/newsroom/irs-releases-tax-inflation-adjustments-for-tax-year-2027-taxpayers-continue-to-benefit-from-the-working-families-tax-cuts"),
    "il_tax": ("Illinois Revenue IL-700-T withholding guide",
               "https://tax.illinois.gov/forms/withholding/currentyear/il-700-t-withholding-guide-tables.html"),
    "ia_tax": ("Iowa Department of Revenue", "https://revenue.iowa.gov"),
    "ssa": ("SSA Social Security wage base", "https://www.ssa.gov/oact/cola/cbb.html"),
    "state_tax": ("2026 state income tax rates (Tax Foundation compilation of state statutes)",
                  "https://taxfoundation.org/data/all/state/state-income-tax-rates-2026/"),
    "geonames": ("GeoNames postal codes (CC BY)", "https://www.geonames.org/export/zip/"),
    "irs_mileage": ("IRS 2026 standard mileage rate",
                    "https://www.irs.gov/newsroom/irs-sets-2026-business-standard-mileage-rate-at-725-cents-per-mile-up-25-cents"),
    "bls_cpi": ("BLS Consumer Price Index", "https://www.bls.gov/cpi/"),
    "uscis_h1b": ("USCIS H-1B Employer Data Hub",
                  "https://www.uscis.gov/tools/reports-and-studies/h-1b-employer-data-hub"),
    "worldbank_ppp": ("World Bank price level ratio (PPP)", "https://data.worldbank.org/indicator/PA.NUS.PPPC.RF"),
    "ecb_fx": ("European Central Bank reference rates",
               "https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html"),
    "dol_lca": ("DOL LCA disclosure data", "https://www.dol.gov/agencies/eta/foreign-labor/performance"),
    "hud_rent": ("HUD Small Area Fair Market Rents", "https://www.huduser.gov/portal/datasets/fmr/smallarea/index.html"),
    "bea_rpp": ("BEA Regional Price Parities", "https://www.bea.gov/data/prices-inflation/regional-price-parities-state-and-metro-area"),
    "usda_food": ("USDA Food Plans (Low-Cost)", "https://www.fna.usda.gov/research/cnpp/usda-food-plans/cost-food-monthly-reports"),
    "bls_ce": ("BLS Consumer Expenditure Survey (one-person homes)", "https://www.bls.gov/cex/"),
    "census_zip": ("Census ZIP (ZCTA) Gazetteer", "https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.html"),
    "warn": ("Big Local News WARN Act notices (Apache 2.0)", "https://github.com/biglocalnews/warn-github-flow"),
    "estimate": ("Rolvi estimate (method in README)", "https://github.com/thetinichaos/rolvi#how-the-numbers-work"),
}

US_STATES = ["AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS",
             "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC",
             "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY"]

# Public repo that hosts the data Release (tag "data")
DATA_REPO = "thetinichaos/rolvi"

# Editable values: key -> (default, kind, source key, description)
# kind: "rate" (0 to 1), "rates" (list of 0 to 1), "money" (>= 0), "number" (>= 0)
DEFAULTS = {
    "federal_standard_deduction": (16_600, "money", "irs_tax", "Federal standard deduction, single"),
    "federal_rates": ([0.10, 0.12, 0.22, 0.24, 0.32, 0.35, 0.37], "rates", "irs_tax",
                      "Federal bracket rates, lowest to highest (7 values)"),
    "il_rate": (0.0495, "rate", "il_tax", "Illinois income tax rate"),
    "il_exemption": (2_925, "money", "il_tax", "Illinois personal exemption"),
    "ia_rate": (0.038, "rate", "ia_tax", "Iowa income tax rate"),
    "social_security_rate": (0.062, "rate", "ssa", "Social Security tax rate"),
    "medicare_rate": (0.0145, "rate", "ssa", "Medicare tax rate"),
    "additional_medicare_rate": (0.009, "rate", "irs_tax", "Extra Medicare tax on pay over $200,000 (single)"),
    "inflation": (0.031, "rate", "bls_cpi", "Yearly inflation on living costs (approx 10 yr CPI avg)"),
    "mileage_rate": (0.725, "money", "irs_mileage", "Car cost per mile"),
    "move_cost_per_mile": (1.50, "money", "estimate", "Moving cost per mile (truck + fuel)"),
    "move_fixed_cost": (500, "money", "estimate", "Fixed moving cost (packing, supplies)"),
    "work_weeks": (48, "number", "estimate", "Work weeks per year"),
    "local_commute_miles": (10, "number", "estimate", "One way miles when living near the office"),
    "far_office_miles": (100, "number", "estimate", "Above this, show move vs travel plans"),
}

# Preferences (not part of the math, never flagged as "custom values").
# key -> (default, kind, description)
PREFS = {
    "report_mode": ("end_of_day", "choice:per_job,end_of_day",
                    "per_job = report after each logged job; end_of_day = report when asked"),
    "home_zip": (None, "zip", "Your home ZIP, used for commute and moving in the tracker"),
    "track_visa": (False, "bool", "Add visa filing facts to each logged job"),
    "track_layoffs": (False, "bool", "Add layoff (WARN) facts to each logged job"),
    "notes_by": ("me", "choice:me,ai",
                 "me = the AI adds a job note only when you ask; ai = it may also add short notes itself"),
}

STATUSES = ["Saved", "Applied", "Screening", "Interview", "Offer", "Rejected", "Withdrawn"]
# Report order: further along first. Rejected and Withdrawn go last.
STATUS_RANK = {"Offer": 1, "Interview": 2, "Screening": 3, "Applied": 4, "Saved": 5,
               "Rejected": 6, "Withdrawn": 7}

# Fixed (not editable in v1).
FEDERAL_BRACKET_LIMITS = [12_800, 52_025, 109_125, 208_325, 264_550, 661_375, float("inf")]   # 2027, single
SOCIAL_SECURITY_WAGE_BASE = 192_300   # 2027
ADDITIONAL_MEDICARE_THRESHOLD = 200_000   # single filer, fixed by law (not inflation adjusted)
ROAD_FACTOR = 1.2
DEFAULT_YEARS = 2


def bedrooms_for(household: int) -> int:
    if household <= 2:
        return 1
    if household <= 4:
        return 2
    return 3


def household_factor(household: int) -> float:
    return 1.0 + 0.6 * (max(household, 1) - 1)


def src(*keys: str) -> list[dict]:
    return [{"name": SOURCES[k][0], "url": SOURCES[k][1]} for k in keys]


SAMPLE_SOURCE = {"name": "SAMPLE demo data (not real, no source)", "url": None}

DISCLAIMER = "Estimates from public data. Not tax, legal or immigration advice."
