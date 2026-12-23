"""Generate the synthetic demo dataset (deterministic): python examples/make_sample.py"""

import csv
import math
import random
from datetime import date, timedelta
from pathlib import Path

rng = random.Random(7)
regions = {"North": 1.0, "South": 0.8, "East": 1.2, "West": 0.9}
products = {"Laptop": 900, "Monitor": 260, "Keyboard": 60, "Headset": 85}
rows = []
day = date(2024, 1, 1)
while day <= date(2025, 12, 31):
    season = 1 + 0.25 * math.sin(2 * math.pi * (day.timetuple().tm_yday - 80) / 365)
    growth = 1 + (day - date(2024, 1, 1)).days / 1500
    for region, weight in regions.items():
        product = rng.choice(list(products))
        units = max(1, round(rng.gauss(12, 3) * weight * season * growth))
        if region == "East" and date(2025, 11, 1) <= day <= date(2025, 11, 30):
            units = max(1, units // 3)  # injected regional slump
        if day == date(2025, 6, 17) and region == "North":
            units *= 12  # injected anomaly
        discount = rng.choice([0, 0, 0, 0.05, 0.1])
        revenue = round(units * products[product] * (1 - discount), 2)
        cost = round(units * products[product] * rng.uniform(0.55, 0.7), 2)
        rows.append([day.isoformat(), region, product, units, discount, revenue, cost])
    day += timedelta(days=1)

out = Path(__file__).with_name("sales.csv")
with out.open("w", newline="") as handle:
    writer = csv.writer(handle)
    writer.writerow(["order_date", "region", "product", "units", "discount", "revenue", "cost"])
    writer.writerows(rows)
print(f"wrote {len(rows)} rows to {out}")
