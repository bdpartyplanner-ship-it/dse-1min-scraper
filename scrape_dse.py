import os
import json
import re
import requests
from datetime import datetime, timezone, timedelta
from playwright.sync_api import sync_playwright

WEBHOOK_URL = "https://script.google.com/macros/s/AKfycbyoSf8fF2UOCSyPT2sok-r_0TigLEBomXgjHqfy6oqdGzvTXUM5CzyYqHus61ctMZHyDg/exec"
CACHE_FILE = "prev_cache.json"

dhaka_tz = timezone(timedelta(hours=6))
now = datetime.now(dhaka_tz)
date_str = now.strftime("%Y-%m-%d")
time_str = now.strftime("%H:%M:00")

parsed_stocks = []

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(
        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
    page = context.new_page()

    sources = [
        "https://dse.com.bd" + "/markets/latest-share-price?sort=ltp",
        "https://amarstock.com" + "/latest-share-price"
    ]

    for url in sources:
        try:
            print(f"Opening {url} ...")
            page.goto(url, wait_until="networkidle", timeout=35000)
            page.wait_for_timeout(3000)

            rows = page.query_selector_all("table tr")
            print(f"Found {len(rows)} table rows on {url}")

            for row in rows:
                cells = [c.inner_text().strip().replace(",", "") for c in row.query_selector_all("td")]
                if len(cells) >= 7:
                    raw_ticker = cells[0] if re.match(r"^[A-Z0-9&-]{2,15}$", cells[0]) else (cells[1] if len(cells) > 1 else "")
                    ticker = raw_ticker.strip()
                    if not ticker or ticker in ("TRADING", "CODE", "DSEX", "DSES", "DS30"):
                        continue

                    nums = []
                    for val in cells:
                        try:
                            nums.append(float(val))
                        except ValueError:
                            pass

                    if len(nums) >= 4:
                        price = nums[0] if nums[0] > 0 else (nums[3] if len(nums) > 3 else 0)
                        cum_vol = int(nums[-1]) if nums[-1] >= 0 else 0
                        if price > 0:
                            parsed_stocks.append({"ticker": ticker, "price": price, "vol": cum_vol})

            if len(parsed_stocks) > 50:
                print(f"Successfully parsed {len(parsed_stocks)} scrips from {url}")
                break
            else:
                parsed_stocks = []
        except Exception as e:
            print(f"Error on {url}: {e}")

    browser.close()

if not parsed_stocks:
    print("No scrips parsed from any source.")
    exit(1)

prev_data = {}
if os.path.exists(CACHE_FILE):
    try:
        with open(CACHE_FILE, "r") as f:
            saved = json.load(f)
            if saved.get("date") == date_str:
                prev_data = saved.get("stocks", {})
    except Exception:
        pass

current_stocks = {}
csv_lines = []

for st in parsed_stocks:
    ticker = st["ticker"]
    price = st["price"]
    cum_vol = st["vol"]

    if ticker in prev_data:
        open_p = prev_data[ticker]["price"]
        one_min_vol = max(0, cum_vol - prev_data[ticker]["vol"])
    else:
        open_p = price
        one_min_vol = cum_vol

    high_p = max(open_p, price)
    low_p = min(open_p, price)
    current_stocks[ticker] = {"price": price, "vol": cum_vol}

    csv_lines.append(f"{ticker},{date_str},{time_str},{open_p:.2f},{high_p:.2f},{low_p:.2f},{price:.2f},{one_min_vol}")

with open(CACHE_FILE, "w") as f:
    json.dump({"date": date_str, "stocks": current_stocks}, f)

payload = {"date": date_str, "csv": "\n".join(csv_lines) + "\n"}
r = requests.post(WEBHOOK_URL, json=payload, timeout=30)
print(f"Sent {len(csv_lines)} scrips -> Google Drive response: {r.text}")
