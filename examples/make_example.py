"""Build a small made-up shop warehouse (DuckDB) with a few planted data problems.

    python examples/make_example.py examples/shop.duckdb
"""
import sys
from datetime import datetime, timedelta

import duckdb

path = sys.argv[1] if len(sys.argv) > 1 else "examples/shop.duckdb"
con = duckdb.connect(path)
con.execute("DROP TABLE IF EXISTS order_items; DROP TABLE IF EXISTS orders; DROP TABLE IF EXISTS customers")
con.execute("CREATE TABLE customers (customer_id INTEGER, email VARCHAR, country VARCHAR, created_at TIMESTAMP)")
con.execute("CREATE TABLE orders (order_id INTEGER, customer_id INTEGER, status VARCHAR, amount DECIMAL(10,2), "
            "currency VARCHAR, ordered_at TIMESTAMP, loaded_at TIMESTAMP)")
con.execute("CREATE TABLE order_items (order_id INTEGER, line_no INTEGER, sku VARCHAR, qty INTEGER, price DECIMAL(10,2))")

base = datetime(2026, 12, 1, 9, 0)
countries = ["IN", "IN", "US", "GB", "IN", "AE"]
customers = [(i, f"user{i}@example.com", countries[i % len(countries)], base - timedelta(days=60 - i))
             for i in range(1, 41)]
customers[7] = (8, None, "IN", customers[7][3])            # planted: missing email
customers[19] = (20, "user19@example.com", "IN", customers[19][3])  # planted: duplicate email
con.executemany("INSERT INTO customers VALUES (?, ?, ?, ?)", customers)

statuses = ["paid", "paid", "shipped", "delivered", "refunded", "paid"]
orders, items = [], []
for i in range(1, 201):
    cust = (i * 7) % 40 + 1
    st = statuses[i % len(statuses)]
    ordered = base + timedelta(hours=i * 1.5)
    amt = round(250 + (i * 37) % 900 + 0.5, 2)
    orders.append((1000 + i, cust, st, amt, "INR", ordered, datetime(2026, 12, 17, 23, 30)))
    for line in range(1, 1 + i % 3 + 1):
        items.append((1000 + i, line, f"SKU-{(i * line) % 25:03d}", 1 + (i + line) % 4, round(amt / (line + 1), 2)))
orders[49] = (1050, 99, "paid", 499.0, "INR", orders[49][5], orders[49][6])        # planted: unknown customer
orders[120] = (1121, 12, "pending_review", 899.0, "INR", orders[120][5], orders[120][6])  # planted: bad status
orders[150] = (1151, 5, "paid", -120.0, "INR", orders[150][5], orders[150][6])     # planted: negative amount
orders.append(orders[10])                                                          # planted: duplicate order id
con.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?)", orders)
items.append(items[5])                                                             # planted: duplicate line
con.executemany("INSERT INTO order_items VALUES (?, ?, ?, ?, ?)", items)
print(f"wrote {path}: {len(customers)} customers, {len(orders)} orders, {len(items)} order lines")
