import os
import json
import requests
from bs4 import BeautifulSoup
from datetime import datetime, timezone, timedelta

WEBHOOK_URL = "https://script.google.com/macros/s/AKfycbyoSf8fF2UOCSyPT2sok-r_0TigLEBomXgjHqfy6oqdGzvTXUM5CzyYqHus61ctMZHyDg/exec"
CACHE_FILE = "prev_cache.json"

dhaka_tz = timezone(timedelta(hours=6))
now = datetime.now(dhaka_tz)
date_str = now.strftime("%Y-%m-%d")
time_str = now.strftime("%H:%M:00")

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
}

url = "https://dsebd.org" + "/latest_share_price_scroll_l.php"
resp = requests.get(url, headers=headers, timeout=20)
resp.raise_for_status()

soup = BeautifulSoup(resp.text, "html.parser")
rows = soup.find_all("tr")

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

for row in rows:
    cells = [c.get_text(strip=True).replace(",", "") for c in row.find_all("td")]
    if len(cells) >= 11:
        ticker = cells[1]
        if not ticker or ticker == "TRADING CODE":
            continue
        try:
            ltp = float(cells[2]) if cells[2] not in ("--", "") else 0.0
            closep = float(cells[5]) if cells[5] not in ("--", "") else 0.0
            price = ltp if ltp > 0 else closep
            cum_vol = int(float(cells[10])) if cells[10] not in ("--", "") else 0
        except ValueError:
            continue

        if price <= 0:
            continue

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

if not csv_lines:
    print("No scrips parsed.")
    exit(1)

with open(CACHE_FILE, "w") as f:
    json.dump({"date": date_str, "stocks": current_stocks}, f)

payload = {"date": date_str, "csv": "\n".join(csv_lines) + "\n"}
r = requests.post(WEBHOOK_URL, json=payload, timeout=30)
print(f"Sent {len(csv_lines)} scrips -> Google Drive response: {r.text}")
