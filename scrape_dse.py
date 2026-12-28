import os
import re
import time
import requests
from datetime import datetime, timezone, timedelta
from playwright.sync_api import sync_playwright

WEBHOOK_URL = os.environ["WEBHOOK_URL"]
dhaka_tz = timezone(timedelta(hours=6))

def get_dhaka_now():
    return datetime.now(dhaka_tz)

now = get_dhaka_now()
date_str = now.strftime("%Y-%m-%d")

# Manual clicks outside market hours run a 1-shot test; scheduled/API runs loop 09:55 -> 14:30
is_single_test = (
    os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
    and (now.weekday() not in (6, 0, 1, 2, 3) or now.hour < 9 or (now.hour == 14 and now.minute > 30) or now.hour > 14)
)

prev_stocks = {}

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


    while True:
        now = get_dhaka_now()
        current_minutes = now.hour * 60 + now.minute

        # Stop cleanly after 2:30 PM (14:30) Dhaka time
        if not is_single_test and current_minutes > (14 * 60 + 30):
            print(f"[{now.strftime('%H:%M:%S')}] Market closed. Stopping session.")
            break

        # Wait between 09:55 and 09:59 until 10:00:00 sharp
        if not is_single_test and current_minutes < (10 * 60):
            print(f"[{now.strftime('%H:%M:%S')}] Warmed up and waiting for 10:00 AM...")
            time.sleep(max(1, 60 - now.second))
            continue

        time_str = now.strftime("%H:%M:00")
        parsed_stocks = []

        for url in sources:
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=25000)
                page.wait_for_timeout(1500)
                rows = page.query_selector_all("table tr")

                for row in rows:
                    cells = [c.inner_text().strip().replace(",", "") for c in row.query_selector_all("td")]
                    if len(cells) < 7:
                        continue

                    ticker = ""
                    ticker_idx = -1
                    for idx in range(min(3, len(cells))):
                        first_line = cells[idx].splitlines()[0].strip() if cells[idx] else ""
                        if re.match(r"^(?=.*[A-Z])[A-Z0-9&-]{2,15}$", first_line) and first_line not in ("TRADING", "CODE", "DSEX", "DSES", "DS30"):
                            ticker = first_line
                            ticker_idx = idx
                            break

                    if not ticker:
                        continue

                    nums = []
                    for val in cells[ticker_idx + 1:]:
                        first_num = val.splitlines()[0].replace("%", "").strip() if val else ""
                        try:
                            nums.append(float(first_num))
                        except ValueError:
                            pass

                    if len(nums) >= 4:
                        ltp = nums[0]
                        close_fallback = nums[3] if len(nums) > 3 else 0.0
                        price = ltp if ltp > 0 else close_fallback
                        cum_vol = int(round(nums[-1])) if nums[-1] >= 0 else 0

                        if price > 0 and cum_vol > 0:
                            parsed_stocks.append({"ticker": ticker, "price": price, "vol": cum_vol})

                if len(parsed_stocks) > 50:
                    break
                else:
                    parsed_stocks = []
            except Exception as e:
                print(f"[{time_str}] Error on {url}: {e}")

        csv_lines = []
        for st in parsed_stocks:
            ticker = st["ticker"]
            price = st["price"]
            cum_vol = st["vol"]

            if ticker in prev_stocks:
                open_p = prev_stocks[ticker]["price"]
                one_min_vol = max(0, cum_vol - prev_stocks[ticker]["vol"])
            else:
                open_p = price
                one_min_vol = cum_vol

            prev_stocks[ticker] = {"price": price, "vol": cum_vol}

            if one_min_vol <= 0:
                continue

            high_p = max(open_p, price)
            low_p = min(open_p, price)
            csv_lines.append(f"{ticker},{date_str},{time_str},{open_p:.2f},{high_p:.2f},{low_p:.2f},{price:.2f},{one_min_vol}")

        if csv_lines:
            try:
                payload = {"date": date_str, "csv": "\n".join(csv_lines) + "\n"}
                r = requests.post(WEBHOOK_URL, json=payload, timeout=25)
                print(f"[{time_str}] Sent {len(csv_lines)} scrips -> {r.text}")
            except Exception as e:
                print(f"[{time_str}] Webhook error: {e}")
        else:
            print(f"[{time_str}] No new volume.")

        if is_single_test:
            break

        # Sleep precisely until :02 seconds of the very next minute
        now_end = get_dhaka_now()
        sleep_sec = max(5, 62 - now_end.second)
        time.sleep(sleep_sec)

    browser.close()
