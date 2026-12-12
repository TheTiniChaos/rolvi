"""Turn a comparison into Markdown or CSV and save it."""

import csv
import io
from datetime import datetime
from pathlib import Path


def unique_path(path: Path) -> Path:
    """Never overwrite an earlier export saved in the same second: add _2, _3..."""
    n, new = 2, path
    while new.exists():
        new = path.with_name(f"{path.stem}_{n}{path.suffix}")
        n += 1
    return new


def safe_folder(folder: str | None) -> Path:
    """Exports only go inside the user's home folder (Documents, Desktop, OneDrive...)."""
    if not folder:
        return default_folder()
    out = Path(folder).expanduser()
    if not out.is_absolute():
        out = Path.home() / out
    out = out.resolve()
    home = Path.home().resolve()
    if out != home and home not in out.parents:
        raise ValueError(f"Can only save inside your home folder ({home}). Pick a folder like Documents or Desktop.")
    return out


def default_folder() -> Path:
    return Path.home() / "Documents" / "Rolvi"


SAMPLE_WARNING = ("> **DEMO DATA:** rent, prices, wages, visa and layoff numbers are SAMPLE values, "
                  "not real. Do not use for decisions.")


def is_sample(r: dict) -> bool:
    return any(s.get("url") is None and "SAMPLE" in s.get("name", "") for s in r.get("sources", []))


def write_file(path: Path, content: str) -> None:
    # newline="" stops Windows from doubling line endings (blank rows in Excel)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(content)


def to_markdown(r: dict) -> str:
    opts = r["options"]
    n_years = len(opts[0]["years"])
    lines = [f"# Job offer comparison ({datetime.now():%Y-%m-%d})", ""]
    if is_sample(r):
        lines += [SAMPLE_WARNING, ""]
    custom = r["custom_values"]
    if isinstance(custom, list) and custom:
        lines.append("**Custom values used:** " + ", ".join(
            f"{c['setting']} = {c['value']} (default {c['default']}, {c['type']})" for c in custom))
        lines.append("")
    lines += ["| | " + " | ".join(o["option"] for o in opts) + " |",
              "|---|" + "---|" * len(opts)]

    def row(label, fn):
        lines.append(f"| {label} | " + " | ".join(fn(o) for o in opts) + " |")

    row("Live in", lambda o: o["home"])
    row("Salary", lambda o: f"${o['salary']:,.0f}")
    row("Take home, year 1", lambda o: f"${o['years'][0]['take_home']:,}")
    row("Living costs, year 1", lambda o: f"${o['years'][0]['living']:,}")
    row("Commute, year 1", lambda o: f"${o['years'][0]['commute']:,}")
    row("Moving (one time, est.)", lambda o: f"${o['years'][0]['moving']:,}")
    for y in range(n_years):
        row(f"Left over, year {y + 1}", lambda o, y=y: f"${o['years'][y]['left_over']:,}")
    row(f"Total left, {n_years} yrs", lambda o: f"**${o['years'][-1]['cumulative']:,}**")
    if any("market" in o for o in opts):
        row("Market pay gap", lambda o: f"{o['market']['gap_pct']}% vs median" if "market" in o else "no data")
    row("Move payback", lambda o: o.get("payback", "-"))
    lines += ["", f"**Bottom line:** {r['bottom_line']}", "", f"_{r['notes']}_", "", "## Sources", ""]
    for s in r["sources"]:
        lines.append(f"- [{s['name']}]({s['url']})" if s["url"] else f"- {s['name']}")
    return "\n".join(lines) + "\n"


def to_csv(r: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["option", "home", "year", "salary", "take_home", "living", "commute",
                "moving", "left_over", "cumulative", "market_gap_pct"])
    for o in r["options"]:
        for y in o["years"]:
            w.writerow([o["option"], o["home"], y["year"], y["salary"], y["take_home"], y["living"],
                        y["commute"], y["moving"], y["left_over"], y["cumulative"],
                        o.get("market", {}).get("gap_pct", "")])
    return buf.getvalue()


def save(r: dict, fmt: str = "md", folder: str | None = None) -> dict:
    fmt = fmt.lower().lstrip(".")
    if fmt not in ("md", "csv"):
        raise ValueError("Format must be 'md' or 'csv'")
    content = to_markdown(r) if fmt == "md" else to_csv(r)
    out_dir = safe_folder(folder)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = unique_path(out_dir / f"rolvi_compare_{datetime.now():%Y%m%d_%H%M%S}.{fmt}")
    write_file(path, content)
    return {"saved_to": str(path), "format": fmt, "content": content,
            "next_step": f"Tell the user the file was saved to this full path: {path}"}
