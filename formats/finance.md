---
file: finance.txt
line: date amount category=word text
sort: date
view: date in month
sum: amount by category
warn: known category
---
# finance.txt — income and expenses

One transaction per line, sorted by date:

    DATE AMOUNT CATEGORY TEXT

```
2026-10-01 +2850.00 salary October
2026-10-01 -950.00 rent October
2026-10-07 -12.50 food Bakery
2026-10-08 -39.90 sport Running shoes discount
```

- AMOUNT is signed with two decimals, `.` as decimal point, in EUR. Other currencies: append `cur:USD`.
- CATEGORY is one lowercase word.
- Totals are computed from the lines (sum by category or month), never stored in the file.
- Budgets and saving goals live in preferences.txt, not here.
