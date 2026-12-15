# Cost & Food-Safety Assumption Sheet (ML-05)

- **Default Shortage Penalty Multiplier**: `1.0x` (applied to unit contribution margin `price - unit_cost`)
- **Minimum Stock-Out Censoring Floor Uplift**: `+12%` (when `leftover_units <= 0` and `units_sold >= units_prepared`)
- **Waste Cost Formula**: `leftover_units * unit_cost` (INR)
- **Lost-Sales Cost Formula**: `unmet_demand_units * (price - unit_cost) * shortage_penalty` (INR)
- **Service Window**: Breakfast 3.5 h; Lunch & Snacks 4.0 h (NFR-01 shelf-life batching enforced)

| Item ID | Item Name | Meal | Price (INR) | Unit Cost (INR) | Gross Margin (INR) | Shortage Cost @ 1x (INR) | Critical Fractile SL | Shelf Life (h) |
|---|---|---|---:|---:|---:|---:|---:|---:|
| dosa | Masala Dosa | Breakfast | 40 | 18 | 22 | 22.0 | 0.550 | 2.0 |
| idli | Idli (2 pcs) | Breakfast | 20 | 9 | 11 | 11.0 | 0.550 | 4.0 |
| biryani | Veg Biryani | Lunch | 70 | 38 | 32 | 32.0 | 0.457 | 4.0 |
| chapati | Chapati & Kurma | Lunch | 45 | 21 | 24 | 24.0 | 0.533 | 4.0 |
| curd-rice | Curd Rice | Lunch | 35 | 16 | 19 | 19.0 | 0.543 | 3.0 |
| lemon-rice | Lemon Rice | Lunch | 40 | 18 | 22 | 22.0 | 0.550 | 5.0 |
| filter-coffee | Filter Coffee | Snacks | 15 | 6 | 9 | 9.0 | 0.600 | 1.0 |
| samosa | Samosa | Snacks | 15 | 7 | 8 | 8.0 | 0.533 | 6.0 |