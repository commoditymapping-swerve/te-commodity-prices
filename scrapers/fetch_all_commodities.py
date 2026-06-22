"""
fetch_all_commodities.py
========================
Scrapes all commodity prices from Trading Economics via tedata (Chrome-based,
no API key required) and loads them into Supabase.

Rules applied:
  - Commodities already in commodity_catalogue with WB_PINK_SHEET source get a
    NEW separate TE-sourced entry (commodity_id suffixed with -te or a clean TE slug).
    The WB entries are untouched.
  - Commodities already in the catalogue with a TE symbol (empty or populated)
    use the existing commodity_id — data is refreshed.
  - Commodities not in the catalogue at all are added and populated.

Requirements:
  pip install tedata supabase python-dotenv
  Google Chrome must be installed.

Usage:
  python fetch_all_commodities.py                  # run all
  python fetch_all_commodities.py crude-oil brent  # run specific commodity_ids
"""

import os
import sys
import time
import logging
from datetime import datetime, timezone

# ── tedata CI fix (MUST be before any tedata import) ────────────────────────
# tedata.__init__ calls os.getlogin() at import time which raises OSError in
# headless/CI environments (no controlling terminal). Patch it first.
_orig_getlogin = os.getlogin
def _safe_getlogin():
    try:
        return _orig_getlogin()
    except OSError:
        return os.environ.get("USER", os.environ.get("LOGNAME", "runner"))
os.getlogin = _safe_getlogin  # type: ignore

import pandas as pd
from dotenv import load_dotenv
from supabase import create_client

# ── Chrome binary path patch (macOS + Linux/CI) ──────────────────────────────
_CHROME_PATHS = {
    "darwin": [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ],
    "linux": [
        # GitHub Actions — browser-actions/setup-chrome installs here
        "/opt/hostedtoolcache/setup-chrome/chromium/stable/x64/chrome",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium-browser",
        "/usr/bin/chromium",
    ],
}

_chrome_binary = None
for _p in _CHROME_PATHS.get(sys.platform, []):
    if os.path.exists(_p):
        _chrome_binary = _p
        break

if _chrome_binary:
    from selenium.webdriver.chrome.options import Options as _ChromeOptions
    _orig_binary_setter = _ChromeOptions.binary_location.fset  # type: ignore

    def _patched_binary_setter(self, value):
        _orig_binary_setter(self, _chrome_binary)  # type: ignore

    _ChromeOptions.binary_location = property(  # type: ignore
        _ChromeOptions.binary_location.fget,
        _patched_binary_setter,
    )

import tedata as ted  # noqa: E402

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

# ── COMMODITY DEFINITIONS ────────────────────────────────────────────────────
# Each entry: (commodity_id, te_slug, name, category, unit, notes)
#
# te_slug is the path component of https://tradingeconomics.com/commodity/{te_slug}
#
# Naming convention for new TE entries that shadow a WB_PINK_SHEET entry:
#   - If the te_slug is different from the existing WB commodity_id → use te_slug as id
#   - If the te_slug matches an existing WB commodity_id → append -te suffix

COMMODITIES = [

    # ── ENERGY ──────────────────────────────────────────────────────────────

    # New TE entries (WB_PINK_SHEET counterparts exist: wti-crude, brent,
    # natural-gas-us, natural-gas-eu)
    ("crude-oil",        "crude-oil",        "Crude Oil WTI",               "energy",       "USD/bbl",    "WTI crude from Trading Economics"),
    ("brent-crude-oil",  "brent-crude-oil",  "Crude Oil Brent",             "energy",       "USD/bbl",    "Brent crude from Trading Economics"),
    ("natural-gas",      "natural-gas",      "Natural Gas US",              "energy",       "USD/MMBtu",  "Henry Hub natural gas from Trading Economics"),
    ("eu-natural-gas",   "eu-natural-gas",   "Natural Gas Europe",          "energy",       "EUR/MWh",    "European natural gas from Trading Economics"),

    # Existing TE entries (use as-is)
    ("gasoline",         "gasoline",         "Gasoline",                    "energy",       "USd/gal",    None),
    ("heating-oil",      "heating-oil",      "Heating Oil",                 "energy",       "USd/gal",    None),
    ("coal-newcastle",   "coal",             "Coal Newcastle",              "energy",       "USD/MT",     "Newcastle thermal coal from Trading Economics"),
    ("uk-gas",           "uk-natural-gas",   "UK Gas",                      "energy",       "GBp/therm",  None),
    ("ethanol",          "ethanol",          "Ethanol",                     "energy",       "USd/gal",    None),
    ("naphtha",          "naphtha",          "Naphtha",                     "energy",       "USD/MT",     None),
    ("propane",          "propane",          "Propane",                     "energy",       "USd/gal",    None),
    ("uranium",          "uranium",          "Uranium",                     "energy",       "USD/lb",     None),
    ("methanol",         "methanol",         "Methanol",                    "energy",       "USD/MT",     None),
    ("coking-coal",      "coking-coal",      "Coking Coal",                 "energy",       "USD/MT",     None),
    ("lng-japan-korea",  "liquefied-natural-gas-japan-korea", "LNG Japan Korea Marker (JKM)", "energy", "USD/MMBtu", None),
    ("natural-gas-de",   "germany-natural-gas-the", "Natural Gas Germany (THE)", "energy",  "EUR/MWh",    "German THE hub natural gas from Trading Economics"),
    ("urals-oil",        "urals-oil",        "Urals Oil",                   "energy",       "USD/bbl",    None),

    # ── METALS ──────────────────────────────────────────────────────────────

    # New TE entries (WB_PINK_SHEET counterparts exist)
    ("gold-te",          "gold",             "Gold",                        "metals",       "USD/t oz",   "Gold spot price from Trading Economics"),
    ("silver-te",        "silver",           "Silver",                      "metals",       "USD/t oz",   "Silver spot price from Trading Economics"),
    ("copper-te",        "copper",           "Copper",                      "metals",       "USD/MT",     "Copper from Trading Economics"),
    ("platinum-te",      "platinum",         "Platinum",                    "metals",       "USD/t oz",   "Platinum from Trading Economics"),
    ("iron-ore-te",      "iron-ore",         "Iron Ore CFR Spot",           "metals",       "USD/MT",     "Iron ore CFR China from Trading Economics"),
    ("aluminum-te",      "aluminum",         "Aluminum",                    "metals",       "USD/MT",     "Aluminum from Trading Economics"),
    ("lead-te",          "lead",             "Lead",                        "metals",       "USD/MT",     "Lead from Trading Economics"),
    ("tin-te",           "tin",              "Tin",                         "metals",       "USD/MT",     "Tin from Trading Economics"),
    ("nickel-te",        "nickel",           "Nickel",                      "metals",       "USD/MT",     "Nickel from Trading Economics"),
    ("zinc-te",          "zinc",             "Zinc",                        "metals",       "USD/MT",     "Zinc from Trading Economics"),

    # Existing TE entries (use as-is)
    ("steel",            "steel",            "Steel",                       "metals",       "USD/MT",     None),
    ("lithium",          "lithium",          "Lithium",                     "metals",       "CNY/MT",     None),
    ("iron-ore-cny",     "iron-ore-cny",     "Iron Ore CNY",                "metals",       "CNY/MT",     "Iron ore denominated in CNY from Trading Economics"),
    ("hrc-steel",        "hrc-steel",        "HRC Steel",                   "metals",       "USD/ST",     None),
    ("silicon",          "silicon",          "Silicon",                     "metals",       "CNY/MT",     None),
    ("scrap-steel",      "scrap-steel",      "Scrap Steel",                 "metals",       "USD/MT",     None),
    ("titanium",         "titanium",         "Titanium",                    "metals",       "USD/MT",     None),
    ("molybdenum",       "molybden",         "Molybdenum",                  "metals",       "USD/MT",     None),

    # ── AGRICULTURAL ────────────────────────────────────────────────────────

    # New TE entries (WB_PINK_SHEET counterparts exist)
    ("soybeans-te",      "soybeans",         "Soybeans",                    "agricultural", "USd/bu",     "Soybeans from Trading Economics"),
    ("wheat-te",         "wheat",            "Wheat",                       "agricultural", "USd/bu",     "Wheat from Trading Economics"),
    ("palm-oil-te",      "palm-oil",         "Palm Oil",                    "agricultural", "MYR/MT",     "Palm oil from Trading Economics"),
    ("rubber-te",        "rubber",           "Rubber",                      "agricultural", "USd/kg",     "Rubber from Trading Economics"),
    ("coffee-te",        "coffee",           "Coffee",                      "agricultural", "USd/lb",     "Coffee from Trading Economics"),
    ("cotton-te",        "cotton",           "Cotton",                      "agricultural", "USd/lb",     "Cotton from Trading Economics"),
    ("rice-te",          "rice",             "Rice",                        "agricultural", "USD/cwt",    "Rice from Trading Economics"),
    ("sugar-te",         "sugar",            "Sugar",                       "agricultural", "USd/lb",     "Sugar from Trading Economics"),
    ("cocoa-te",         "cocoa",            "Cocoa",                       "agricultural", "USD/MT",     "Cocoa from Trading Economics"),
    ("tea-te",           "tea",              "Tea",                         "agricultural", "USd/kg",     "Tea from Trading Economics"),
    ("sunflower-oil-te", "sunflower-oil",    "Sunflower Oil",               "agricultural", "USD/MT",     "Sunflower oil from Trading Economics"),
    ("rapeseed-oil-te",  "rapeseed-oil",     "Rapeseed Oil",                "agricultural", "EUR/MT",     "Rapeseed oil from Trading Economics"),
    ("barley-te",        "barley",           "Barley",                      "agricultural", "USD/MT",     "Barley from Trading Economics"),
    ("corn-te",          "corn",             "Corn",                        "agricultural", "USd/bu",     "Corn from Trading Economics"),
    ("beef-te",          "beef",             "Beef",                        "agricultural", "USd/lb",     "Beef from Trading Economics"),

    # Existing TE entries (use as-is)
    ("lumber",           "lumber",           "Lumber",                      "agricultural", "USD/1000 bd ft", None),
    ("cheese",           "cheese",           "Cheese",                      "agricultural", "USD/lb",     None),
    ("milk",             "milk",             "Milk",                        "agricultural", "USD/cwt",    None),
    ("orange-juice",     "orange-juice",     "Orange Juice",                "agricultural", "USd/lb",     None),
    ("canola",           "canola",           "Canola",                      "agricultural", "CAD/MT",     None),
    ("oat",              "oat",              "Oat",                         "agricultural", "USd/bu",     None),
    ("wool",             "wool",             "Wool",                        "agricultural", "USd/kg",     None),
    ("butter",           "butter",           "Butter",                      "agricultural", "USD/MT",     None),
    ("potatoes",         "potatoes",         "Potatoes",                    "agricultural", "EUR/100kg",  None),

    # ── INDUSTRIAL ──────────────────────────────────────────────────────────

    # Existing TE entries (use as-is)
    ("cobalt",           "cobalt",           "Cobalt",                      "industrial",   "USD/MT",     None),
    ("cobalt-hydroxide", "cobalt-hydroxide", "Cobalt Hydroxide",            "industrial",   "USD/MT",     "Cobalt hydroxide from Trading Economics"),
    ("palladium",        "palladium",        "Palladium",                   "industrial",   "USD/t oz",   None),
    ("rhodium",          "rhodium",          "Rhodium",                     "industrial",   "USD/t oz",   None),
    ("phosphorus",       "phosphorus",       "Phosphorus",                  "industrial",   "USD/MT",     None),
    ("polyethylene",     "polyethylene",     "Polyethylene",                "industrial",   "USD/MT",     None),
    ("polyvinyl",        "polyvinyl",        "Polyvinyl",                   "industrial",   "USD/MT",     None),
    ("polypropylene",    "polypropylene",    "Polypropylene",               "industrial",   "USD/MT",     None),
    ("synthetic-rubber", "synthetic-rubber", "Synthetic Rubber",            "industrial",   "USD/MT",     None),
    ("soda-ash",         "soda-ash",         "Soda Ash",                    "industrial",   "USD/MT",     None),
    ("neodymium",        "neodymium",        "Neodymium",                   "industrial",   "CNY/MT",     None),
    ("styrene",          "styrene",          "Styrene",                     "industrial",   "USD/MT",     "Styrene from Trading Economics"),
    ("sulfur",           "sulfur",           "Sulfur",                      "industrial",   "USD/MT",     None),
    ("tellurium",        "tellurium",        "Tellurium",                   "industrial",   "USD/kg",     None),
    ("bitumen",          "bitumen",          "Bitumen",                     "industrial",   "USD/MT",     None),
    ("magnesium",        "magnesium",        "Magnesium",                   "industrial",   "CNY/MT",     None),
    ("gallium",          "gallium",          "Gallium",                     "industrial",   "CNY/kg",     None),
    ("germanium",        "germanium",        "Germanium",                   "industrial",   "USD/kg",     None),
    ("manganese",        "manganese",        "Manganese",                   "industrial",   "CNY/MT",     None),
    ("indium",           "indium",           "Indium",                      "industrial",   "USD/kg",     None),
    ("kraft-pulp",       "kraft-pulp",       "Kraft Pulp",                  "industrial",   "USD/MT",     None),

    # ── FERTILIZER ──────────────────────────────────────────────────────────

    # New TE entries (WB_PINK_SHEET counterparts exist: urea, dap)
    ("urea-te",          "urea",             "Urea",                        "fertilizer",   "USD/MT",     "Urea from Trading Economics"),
    ("di-ammonium",      "di-ammonium",      "Di-Ammonium Phosphate (DAP)", "fertilizer",   "USD/MT",     "DAP from Trading Economics"),

    # ── LIVESTOCK ───────────────────────────────────────────────────────────

    # Existing TE entries (use as-is)
    ("feeder-cattle",    "feeder-cattle",    "Feeder Cattle",               "livestock",    "USd/lb",     None),
    ("live-cattle",      "live-cattle",      "Live Cattle",                 "livestock",    "USd/lb",     None),
    ("lean-hogs",        "lean-hogs",        "Lean Hogs",                   "livestock",    "USd/lb",     None),
    ("beef",             "beef",             "Beef",                        "livestock",    "USd/lb",     None),
    ("poultry",          "poultry",          "Poultry",                     "livestock",    "USd/lb",     None),
    ("eggs-us",          "eggs-us",          "Eggs US",                     "livestock",    "USd/doz",    None),
    ("eggs-ch",          "eggs-ch",          "Eggs CH",                     "livestock",    "CHF/unit",   None),
    ("salmon",           "salmon",           "Salmon",                      "livestock",    "NOK/kg",     None),
]


def upsert_catalogue(commodity_id: str, name: str, category: str, unit: str,
                     te_slug: str, notes: str | None):
    record = {
        "commodity_id": commodity_id,
        "name":         name,
        "category":     category,
        "unit":         unit,
        "te_symbol":    te_slug,
        "active":       True,
    }
    if notes:
        record["notes"] = notes
    supabase.table("commodity_catalogue").upsert(
        record, on_conflict="commodity_id"
    ).execute()


def _click_time_button(driver, label: str) -> bool:
    """Click a time-range button (e.g. '1Y', '5Y', '10Y') on the TE commodity chart."""
    js = """
        const label = arguments[0];
        const container = document.querySelector(
            '#trading_chart > div > div.iChart-wrapper-footer > div.iChart-menu2-bottom-cnt-horizontal'
        );
        if (!container) return false;
        const allBtns = container.querySelectorAll('div, span, a, button');
        const btn = Array.from(allBtns).find(
            el => el.children.length === 0 && el.textContent.trim() === label
        );
        if (btn) { btn.click(); return true; }
        return false;
    """
    clicked = driver.execute_script(js, label)
    if clicked:
        time.sleep(3)
    return bool(clicked)


def scrape_series(scr, te_slug: str, time_range: str = "10Y") -> pd.Series:
    """Scrape a commodity series. time_range controls the chart view: '10Y' for
    weekly historical data, '1Y' for daily data."""
    url = f"https://tradingeconomics.com/commodity/{te_slug}"
    for attempt in range(1, 4):
        try:
            scraped = ted.scrape_chart(scraper=scr, url=url, browser="chrome")
            # tedata always clicks 10Y internally; if we want 1Y, re-click and re-scrape
            if time_range != "10Y" and scraped is not None:
                if _click_time_button(scraped.driver, time_range):
                    log.info(f"    Switched chart to {time_range}")
                    scraped.series_from_highcharts()
                else:
                    log.warning(f"    Could not click {time_range} button, using 10Y data")
            series = scraped.series
            if series is None or len(series) == 0:
                raise ValueError("Empty series")
            return series
        except Exception as e:
            log.warning(f"    Attempt {attempt} failed: {e}")
            if attempt < 3:
                time.sleep(3)
                scr = ted.TE_Scraper(use_existing_driver=False, browser="chrome")
            else:
                raise RuntimeError(f"All 3 scrape attempts failed for {url}") from e
    return pd.Series()  # unreachable


def parse_series(series: pd.Series, commodity_id: str) -> list[dict]:
    if not isinstance(series.index, pd.DatetimeIndex):
        series.index = pd.to_datetime(series.index)

    ingested_at = datetime.now(timezone.utc).isoformat()
    records = []

    for date, value in series.items():
        try:
            price = float(value)
            if price <= 0:
                continue
        except (TypeError, ValueError):
            continue
        records.append({
            "commodity_id": commodity_id,
            "period":       date.strftime("%Y-%m-%d"),
            "price_usd":    round(price, 6),
            "price_inr":    None,
            "inr_usd_rate": None,
            "ingested_at":  ingested_at,
        })

    records.sort(key=lambda x: x["period"])
    return records


def load_to_supabase(records: list[dict], commodity_id: str) -> int:
    if not records:
        log.warning(f"  No records to insert for {commodity_id}")
        return 0

    # Find the latest period already in Supabase for this commodity
    latest = (
        supabase.table("commodity_prices")
        .select("period")
        .eq("commodity_id", commodity_id)
        .order("period", desc=True)
        .limit(1)
        .execute()
    )
    cutoff = latest.data[0]["period"] if latest.data else None

    if cutoff:
        new_records = [r for r in records if r["period"] > cutoff]
        log.info(f"  Latest in DB: {cutoff} — {len(new_records)} new rows to append")
    else:
        new_records = records
        log.info(f"  No existing data — inserting all {len(new_records)} rows")

    if not new_records:
        return 0

    inserted = 0
    for i in range(0, len(new_records), 100):
        batch = new_records[i:i + 100]
        try:
            supabase.table("commodity_prices").insert(batch).execute()
            inserted += len(batch)
        except Exception as e:
            log.error(f"  Batch insert error: {e}")

    return inserted


def _has_existing_data(commodity_id: str) -> bool:
    """Check if Supabase already has price data for this commodity."""
    result = (
        supabase.table("commodity_prices")
        .select("period")
        .eq("commodity_id", commodity_id)
        .limit(1)
        .execute()
    )
    return bool(result.data)


def process_commodity(scr, commodity_id: str, te_slug: str, name: str,
                       category: str, unit: str, notes: str | None,
                       force_backfill: bool = False) -> bool:
    log.info(f"  [{commodity_id}] Upserting catalogue...")
    upsert_catalogue(commodity_id, name, category, unit, te_slug, notes)

    has_data = _has_existing_data(commodity_id)

    if force_backfill or not has_data:
        log.info(f"  [{commodity_id}] {'Forced backfill' if force_backfill else 'No existing data'} — 10Y (weekly)...")
        time_range = "10Y"
    else:
        log.info(f"  [{commodity_id}] Existing data found — daily update with 1Y...")
        time_range = "1Y"

    try:
        series  = scrape_series(scr, te_slug, time_range=time_range)
        records = parse_series(series, commodity_id)
        n       = load_to_supabase(records, commodity_id)
        log.info(f"  [{commodity_id}] ✓ {n} rows loaded ({time_range} scrape)")
        return True
    except Exception as e:
        log.error(f"  [{commodity_id}] ✗ FAILED: {e}")
        return False


def main():
    args = sys.argv[1:]
    force_backfill = "--backfill" in args
    if force_backfill:
        args.remove("--backfill")

    filter_ids = set(args) if args else set()
    target = [c for c in COMMODITIES if not filter_ids or c[0] in filter_ids]

    if not target:
        log.error(f"No matching commodity_ids found for: {filter_ids}")
        sys.exit(1)

    log.info("=" * 70)
    log.info(f"fetch_all_commodities — {len(target)} commodities to process")
    log.info("=" * 70)

    scr = ted.TE_Scraper(use_existing_driver=False, browser="chrome")

    succeeded, failed = [], []

    for i, (commodity_id, te_slug, name, category, unit, notes) in enumerate(target, 1):
        log.info(f"\n[{i}/{len(target)}] {name} ({commodity_id})")
        ok = process_commodity(scr, commodity_id, te_slug, name, category, unit, notes,
                               force_backfill=force_backfill)
        (succeeded if ok else failed).append(commodity_id)
        time.sleep(1)  # brief pause between scrapes

    log.info("\n" + "=" * 70)
    log.info(f"Done. {len(succeeded)} succeeded, {len(failed)} failed.")
    if failed:
        log.warning(f"Failed commodity_ids: {failed}")
    log.info("=" * 70)


if __name__ == "__main__":
    main()
