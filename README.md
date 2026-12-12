# Rolvi

**Know what you're getting.** Compare job offers by the money you actually keep, and track every job you apply to.

An MCP server that answers one question: **which job offer actually leaves me more money?**

You ask in plain English inside your AI app:

> "Company B offers $80,000 in Chicago, 2 days a week in office. Company A offers $70,000 in Des Moines, close to home, also 2 days. I live in 50309. Which one should I take?"

Rolvi works out, for each offer:

- Pay after federal, state and FICA taxes
- Rent, food, utilities, transport and healthcare where you would live
- Commute cost for your office days, and the tipping point where a closer job starts to win
- Additional moving cost (estimate), if the office is far
- Money left over for year 1, year 2 (or any number of years), with inflation
- When a move pays for itself
- How the offer compares to market pay for that title: the city if it has 10+ filings, else its metro area (Des Moines + West Des Moines + Ankeny...), else the state. One number, and it says which area
- A source link for every number

Only when you ask: visa filing facts and layoff history for a company. Rolvi never scores or rates companies.

**Job tracker:** while your AI tailors your resume for a job, Rolvi logs the job and works out what it is really worth (take home, living costs, commute or move, market pay). Get a report after each job, or one report at the end of the day.

Save any comparison or report as **Markdown** (Notepad, Obsidian, OneNote, Notion) or **CSV** (Excel, Google Sheets).

> **Status: v0.5.0.** Covers every US ZIP, federal and state taxes for all 50 states + DC plus big city and county taxes, official living costs, market pay by city or metro area, visa and layoff facts.

## Install

### Claude Desktop (easiest, no setup)

1. Download **[rolvi.mcpb](https://github.com/thetinichaos/rolvi/releases/latest/download/rolvi.mcpb)**
2. Open **Claude Desktop** → click your name (bottom left) → **Settings** → **Extensions**
3. Drag `rolvi.mcpb` into that window (or use **Advanced settings → Install Extension…** and pick the file)
4. Click **Install**
5. Start a new chat and ask: "Compare $80,000 in Chicago vs $70,000 in Des Moines, I live in 50014"

No Python, no config file. The first answer may say the data is still downloading: ask again after a minute.

Don't see **Extensions** in Settings? Update Claude Desktop first.

### Other apps (VS Code, Cursor, Claude Code, Gemini CLI)

**Step 1. Install uv** (a small tool that runs Python apps). Open a terminal and paste one line:

- Windows (PowerShell): `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
- Mac or Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`

Close and reopen the terminal after.

**Step 2. Add Rolvi to your app.**

**VS Code (GitHub Copilot, agent mode):** create `.vscode/mcp.json` in your folder:

```json
{
  "servers": {
    "rolvi": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--from", "git+https://github.com/thetinichaos/rolvi", "rolvi"]
    }
  }
}
```

**Cursor** (`.cursor/mcp.json`) or **Gemini CLI** (`~/.gemini/settings.json`):

```json
{
  "mcpServers": {
    "rolvi": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/thetinichaos/rolvi", "rolvi"]
    }
  }
}
```

**Claude Code:**

```
claude mcp add rolvi -- uvx --from git+https://github.com/thetinichaos/rolvi rolvi
```

**Step 3.** Restart the app and ask your question.

## Updating

**New data** (layoffs, rents, pay and more get refreshed every few months): nothing to do. Rolvi checks once a week and downloads new data by itself. Want it right now? Ask your AI: "Update Rolvi data."

**New version of the app:**

- Claude Desktop: download the new [rolvi.mcpb](https://github.com/thetinichaos/rolvi/releases/latest/download/rolvi.mcpb) and install it the same way (Settings → Extensions). Your saved jobs and settings stay.
- Other apps: run this once, then restart the app: `uvx --refresh --from git+https://github.com/thetinichaos/rolvi rolvi download-data`

Your saved jobs and settings live in `~/.rolvi` on your computer. Updates never delete them.

What changed in each version: see [Releases](https://github.com/thetinichaos/rolvi/releases).

## Data

- The first time it starts, Rolvi downloads its data (about 25 MB) to `~/.rolvi/data`. This takes a few seconds, then everything runs on your computer.
- It checks once a week for newer data. No internet? It keeps using what you have.
- If the download fails, answers use a small DEMO set and say so clearly.

## Tools

| Tool | What it does |
| --- | --- |
| `compare_offers` | Full side by side of 2+ offers, money left per year, payback month |
| `export_comparison` | Save the last comparison as `.md` or `.csv` (default folder `Documents/Rolvi`) |
| `take_home` | Pay after taxes, any US state, plus city and county taxes when you give ZIPs (one overall tax number) |
| `living_costs` | Monthly costs for a ZIP |
| `commute_cost` | Yearly commute miles and cost |
| `moving_cost` | Additional moving cost estimate |
| `market_pay` | 25th, median, 75th percentile pay for a title (city, metro or state) |
| `visa_filings` | H-1B approvals and denials by fiscal year, US only (only when asked) |
| `layoff_history` | WARN layoff notices (only when asked) |
| `log_application` | Log a job you applied to, with the money math |
| `update_application` | Change status (Saved, Applied, Screening, Interview, Offer, Rejected, Withdrawn), notes, pay |
| `list_applications` | All logged jobs, filter by status or date |
| `daily_report` | Today's jobs side by side, sorted by money left; can save md/csv |
| `export_applications` | Full tracker as csv (Excel, Tableau) or md. Set include_notes to false to leave notes (and contacts' names) out when sharing |
| `add_note` | Add a dated note to a job: contacts, referrals, recruiter calls. Notes are only added, never overwritten. Notes the AI adds on its own start with "AI:" |
| `clear_applications` | Delete all logged jobs to start fresh (asks to confirm first) |
| `show_settings` | Every value you can change, its default and source |
| `update_setting` | Save your own value (used from then on), plain text, no quotes |
| `set_preferences` | Report mode, home ZIP, visa and layoff tracking, and who may add job notes (you only, or the AI too) |
| `reset_settings` | Go back to defaults |
| `update_data` | Download the newest data now (it also updates weekly by itself) |

Also: prompts `compare_my_offers`, `log_this_job`, `todays_report`, `negotiation_email`, and resource `data://sources`.

## Job tracker

1. Set your home ZIP once: "Set my home ZIP to 50014."
2. Paste a job post while tailoring your resume: "Tailor my resume for this and log the job."
3. Rolvi saves the job with: company, title, place, work mode, posted pay, market pay, take home, living costs, commute or move, money left in year 1, status.
4. At the end of the day: "Today's report." Save it as md or csv.

**No made-up numbers:** if the job post has no salary, the posted pay columns stay empty and a market estimate goes in separate, labeled columns. Anything unknown (company not found, office ZIP missing) stays empty, never 0. Market pay from fewer than 3 records is marked LOW DATA.

**Titles:** short forms are understood (BA, BSA, DA, DS, DE), level words are ignored (Sr., II), and long titles fall back to the core role ("Strategy & Business Analyst" uses Business Analyst data).

**Typos:** if a company is not found, Rolvi suggests close names ("Did you mean Sample Corp B?").

**Report mode:** `end_of_day` (default, just confirms each job) or `per_job` (full report after each job). Change with "set report_mode to per_job".

**Visa and layoffs (off by default, US jobs only):** turn on with `track_visa` or `track_layoffs`. Visa facts follow the USCIS H-1B Employer Data Hub: approvals and denials per company per fiscal year. Layoffs come from state WARN notices. Facts only, no company score. Past sponsorship does not promise future sponsorship.

**Jobs outside the US:** give a city and country ("Bengaluru, India"). You get the tracker, salary in the local currency, and a country-level cost of living estimate (World Bank price levels), which you can replace with your own monthly costs. Taxes, take home, money left over, visa and layoff facts are US only.

**Report order:** status first (Offer, Interview, Screening, Applied, Saved, then Rejected and Withdrawn), then salary high to low. Salaries in different currencies are converted to your most used currency only for sorting; every job still shows its own currency.

## Change any value

Defaults are the current official numbers. You can change them two ways:

- **Just once:** "Compare these with 4% inflation." Nothing is saved.
- **Saved:** "Always use 65 cents per mile." Saved on your computer in `~/.rolvi/settings.json`.

Preferences: `report_mode`, `home_zip`, `track_visa`, `track_layoffs`.

Math values you can change: federal standard deduction, federal bracket rates, Illinois rate and exemption, Iowa rate, Social Security and Medicare rates, extra Medicare rate on pay over $200,000, inflation, mileage rate, moving cost per mile, fixed moving cost, work weeks, local commute miles, far office distance.

Any answer using changed values says so at the top, so numbers are never mistaken for official ones.

## Defaults

- One person, 1 bedroom, 2 years
- Living costs grow with inflation (3.1%, approx 10 year CPI average)
- Salary stays flat unless you give a yearly raise
- Optional: household size, raise %, other income, extra monthly costs (gym, misc)

## How the numbers work

- **Taxes:** 2027 IRS brackets and Social Security wage base, single filer, standard deduction, plus state income tax for all 50 states + DC (2027 rules where the state has published them, else 2026; each answer says which). Checked against official state sources in December 2026. Answers show one overall tax number. City and county taxes are added for NYC, Yonkers, Philadelphia, Columbus, Cleveland, Cincinnati, Toledo, Akron, Dayton, Detroit, Kansas City, St. Louis and every Maryland and Indiana county: where you live, plus the office city by office days (Philadelphia counts every day). Small tax credits are not included. You are taxed by the state you live in.
- **Office days:** taken from the job post or from you (a number, or a range like 2-3). Not mentioned: Rolvi assumes 2 a week and shows the tipping point, the number of office days where the better offer changes (checked from 2 to 5).
- **Commute:** ZIP to ZIP straight line x 1.2 road factor x 2 x office days x 48 weeks x IRS rate ($0.725/mile). Same ZIP counts as 10 miles each way.
- **Far office (over 100 miles):** shows two plans, "move" (live near the office) and "travel" (keep your home).
- **Moving:** miles x $1.50 + $500 fixed + 1 month security deposit.
- **Living costs:** rent by ZIP. Food, utilities, transport and healthcare are national figures for one person x the metro price level: food = half the meals cooked at home (USDA Low-Cost plan) plus eating out (BLS, working singles); utilities, transport and healthcare from the BLS Consumer Expenditure Survey. Transport leaves out the commute, which has its own line. Bigger households scale these up.
- **Payback:** months until the extra monthly money from a move covers the moving cost.

## Limits

- Other local taxes are not included: smaller Ohio cities, Ohio school districts, Pennsylvania township taxes (about 1%), other Michigan cities. Cities matched by ZIP name are marked approx, since a ZIP can cross a city line.
- Market pay comes from visa (LCA) filings, so it leans toward sponsored jobs and larger employers.
- A visa filing does not mean a job is open now.
- Distances are straight line x 1.2, so they can differ from map apps by 10 to 20%.
- Moving and commute costs are estimates.
- Your salary and ZIP stay on your computer.
- **Not tax, legal or immigration advice.**

## Data sources and credits

| Data | Source | Notes |
|---|---|---|
| H-1B sponsorship | [USCIS H-1B Employer Data Hub](https://www.uscis.gov/tools/reports-and-studies/h-1b-employer-data-hub) | FY2016+, US government work |
| Market pay | [DOL LCA disclosure data](https://www.dol.gov/agencies/eta/foreign-labor/performance) | FY2016+, last 3 years used for medians |
| Metro areas | [Census metro and micro area delineations](https://www.census.gov/geographies/reference-files/time-series/demo/metro-micro/delineation-files.html) (public domain) | 2023 list, counties per area |
| Layoffs | State WARN notices, combined and cleaned by [Big Local News](https://github.com/biglocalnews/warn-github-flow) (Stanford), Apache 2.0 | 43 states + DC; some states publish no dates, NY/CT history starts 2026 |
| Rent | [HUD Small Area and county Fair Market Rents](https://www.huduser.gov/portal/datasets/fmr/smallarea/index.html) | FY2026 |
| Food | [USDA Food Plans](https://www.fna.usda.gov/research/cnpp/usda-food-plans/cost-food-monthly-reports) (Low-Cost) and BLS eating-out spending | Oct 2026 plan, 2025 survey |
| Utilities, transport, healthcare | [BLS Consumer Expenditure Survey](https://www.bls.gov/cex/) (one-person homes) | 2024 |
| US price levels | [BEA Regional Price Parities](https://www.bea.gov/data/prices-inflation/regional-price-parities-state-and-metro-area) | State level |
| ZIP codes | [GeoNames](https://www.geonames.org/) postal codes | **CC BY: data from GeoNames (www.geonames.org)** |
| Country price levels | [World Bank](https://data.worldbank.org/indicator/PA.NUS.PPPC.RF) | **CC BY 4.0: source World Bank** |
| Exchange rates | [European Central Bank](https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html) | Reference rates |
| State income tax | [Tax Foundation 2026 compilation of state statutes](https://taxfoundation.org/data/all/state/state-income-tax-rates-2026/) | 2026 |
| Federal tax, mileage | IRS, SSA | 2026 |
