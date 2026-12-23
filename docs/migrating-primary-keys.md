---
title: Migrating primary keys to Snowflake IDs
description: A step-by-step plan for moving an existing table from auto-increment or UUID primary keys to snowflakekit IDs, with a backfill that keeps old rows in time order.
---

# Migrating primary keys to Snowflake IDs

This guide moves a table that already has data from an auto-increment or UUID primary key
to Snowflake IDs, without downtime. The steps are the same for both; the SQL below is
generic, so adjust the syntax to your database. Read [Storing IDs in databases](storing-ids.md)
first for the column type.

The plan: add a new column, backfill it, write to both columns, move the foreign keys, then
swap the primary key. Every step can be rolled back until the last one.

## 1. Pick the layout and epoch

An ID does not say which layout made it, so decide once and keep it with the data.

`compose()` refuses a time before the epoch, so the epoch must be earlier than your oldest
row. The default epoch is 2024-08-10; a table with older rows needs its own `epoch_ms`:

```python
from datetime import datetime, timezone

from snowflakekit import ConfigError, SnowflakeConfig

oldest = int(datetime(2019, 3, 1, tzinfo=timezone.utc).timestamp() * 1000)

try:
    SnowflakeConfig().compose(timestamp_ms=oldest)
except ConfigError as exc:
    print(exc)  # timestamp_ms ... is before the epoch ...

config = SnowflakeConfig(epoch_ms=int(datetime(2019, 1, 1, tzinfo=timezone.utc).timestamp() * 1000))
print(config.compose(timestamp_ms=oldest))
```

Use this same config for every generator from now on.

## 2. Add the new column

Add it as nullable, with no default, so the change is instant:

```sql
ALTER TABLE orders ADD COLUMN snowflake_id BIGINT;
```

## 3. Reserve a worker ID for the backfill

Backfilled IDs are built from old timestamps, but rows created while you migrate, or a clock
that was set back, could still produce the same time as a live ID. Give the backfill a worker
ID that no live generator uses (for example the highest one, 31 in the default layout) and keep
it out of your worker-ID provider. Then a backfilled ID can never equal a live one.

Old rows can share a millisecond, so count the sequence per millisecond. The sequence has
4096 values in the default layout.

```python
import sqlite3
from datetime import datetime, timezone

from snowflakekit import SnowflakeConfig, SnowflakeGenerator

config = SnowflakeConfig()
BACKFILL_WORKER = config.max_worker_id  # reserved: no live generator may use it

db = sqlite3.connect(":memory:")
db.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, created_at TEXT, snowflake_id INTEGER)")
db.execute("CREATE TABLE order_items (id INTEGER PRIMARY KEY, order_id INTEGER, order_snowflake_id INTEGER)")
db.executemany(
    "INSERT INTO orders (id, created_at) VALUES (?, ?)",
    [(1, "2025-01-01 10:00:00"), (2, "2025-01-01 10:00:00"), (3, "2025-01-02 09:30:00")],
)
db.executemany("INSERT INTO order_items (order_id) VALUES (?)", [(1,), (1,), (3,)])

# Backfill in primary-key order, one batch at a time on a real table.
last_ms, sequence = None, 0
for old_id, created_at in db.execute("SELECT id, created_at FROM orders ORDER BY created_at, id").fetchall():
    ms = int(datetime.fromisoformat(created_at).replace(tzinfo=timezone.utc).timestamp() * 1000)
    sequence = sequence + 1 if ms == last_ms else 0
    last_ms = ms
    new_id = config.compose(timestamp_ms=ms, worker_id=BACKFILL_WORKER, sequence=sequence)
    db.execute("UPDATE orders SET snowflake_id = ? WHERE id = ?", (new_id, old_id))

ids = [row[0] for row in db.execute("SELECT snowflake_id FROM orders ORDER BY id")]
assert ids == sorted(ids) and len(set(ids)) == 3  # old rows keep their time order

# Live IDs use any other worker ID, so they cannot collide with the backfill.
live = SnowflakeGenerator(config, worker_ids=0).next_id()
assert live not in ids
```

On a real table, run the backfill in batches (for example 10,000 rows per transaction) and
order by `created_at`, then by the old key, so the order of old rows survives.

## 4. Write both columns

Deploy the application so every new row gets a Snowflake ID in `snowflake_id`
(and still gets its old key). Then run the backfill once more for the rows created while
you deployed: `WHERE snowflake_id IS NULL`. When nothing is left, add the constraints:

```sql
ALTER TABLE orders ALTER COLUMN snowflake_id SET NOT NULL;
CREATE UNIQUE INDEX CONCURRENTLY orders_snowflake_id_key ON orders (snowflake_id);
```

(`CONCURRENTLY` is PostgreSQL; other databases have their own online index syntax.)

## 5. Move the foreign keys

For every table that points at `orders`, repeat the pattern: add a nullable column, fill it
from the parent, then add the constraint.

```python
import sqlite3

db = sqlite3.connect(":memory:")
db.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, snowflake_id INTEGER)")
db.execute("CREATE TABLE order_items (id INTEGER PRIMARY KEY, order_id INTEGER, order_snowflake_id INTEGER)")
db.execute("INSERT INTO orders VALUES (1, 111), (2, 222)")
db.execute("INSERT INTO order_items (order_id) VALUES (1), (1), (2)")

db.execute(
    "UPDATE order_items SET order_snowflake_id = "
    "(SELECT o.snowflake_id FROM orders o WHERE o.id = order_items.order_id)"
)
assert [r[0] for r in db.execute("SELECT order_snowflake_id FROM order_items ORDER BY id")] == [111, 111, 222]
```

Change the application to read and write the new foreign-key column, then add the foreign
key on `order_snowflake_id` once the child column has no `NULL` left.

## 6. Swap the primary key

When nothing reads the old key any more, swap in one short transaction:

```sql
BEGIN;
ALTER TABLE orders DROP CONSTRAINT orders_pkey;
ALTER TABLE orders ADD PRIMARY KEY USING INDEX orders_snowflake_id_key;
COMMIT;
```

Keep the old column for a release or two (rename it to `legacy_id`) so you can roll back and
so old links and logs still resolve. Drop it when you are sure.

If the old key was a UUID that appears in public URLs or other systems' data, keep it as a
unique column. The Snowflake ID replaces it as the primary key, not as the public identifier.

## Pitfalls

- **Collisions with live IDs.** Use a reserved worker ID for the backfill (step 3) and never
  hand that ID to a generator.
- **Epoch before the oldest row.** `compose()` raises `ConfigError` for a time before the
  epoch. Choose `epoch_ms` first (step 1) and never change it after IDs exist.
- **More than 4096 old rows in one millisecond.** The sequence runs out in the default layout.
  This happens with bulk imports stamped with one timestamp. Spread them by one millisecond
  each, or accept that those rows share a time and use the worker or node fields too.
- **JSON numbers.** A 63-bit ID does not survive `JSON.parse` in browsers and Node.js, which
  round it to a float. Send IDs to clients as strings (see [Encodings](encodings.md) for
  shorter forms), and read them back as strings.
- **Indexes while you backfill.** Build the unique index after the backfill, not before: it
  is faster and the writes are not slowed.
