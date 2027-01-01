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

## 3. Reserve a node ID for the backfill

Backfilled IDs are built from old timestamps, but rows created while you migrate, or a clock
that was set back, could still produce the same time as a live ID. Give the backfill a node ID
that no live generator uses, `config.max_node_id` (31 in the default layout). This needs a
layout with a node field.

Check how your live generators get their node ID. The Redis, PostgreSQL, MySQL, etcd and
ZooKeeper providers default to `target="combined"`, which leases the node and worker IDs
together and can hand out the reserved node. Pass `target="worker"`, so the node ID always comes
from the config (`node_id=0` by default), and deploy that before the backfill. The default layout
then has 32 slots, so at most 32 generators can run at once on one node ID.
`HostnameHashProvider` and `PrivateIPProvider` also choose the node ID by default, so they can
pick the reserved one too. See [Worker IDs](worker-ids.md) for the providers.

Old rows can share a millisecond, so count the sequence per millisecond. The sequence has
4096 values in the default layout. Keep `last_ms` and `sequence` across batches: one
millisecond can be split between two batches, and a sequence that restarts at 0 repeats IDs.

The example reads `created_at` as UTC; if your column holds local time, convert it first, or
every ID shifts.

```python
import sqlite3
from datetime import datetime, timezone

from snowflakekit import SnowflakeConfig, SnowflakeGenerator

config = SnowflakeConfig()
BACKFILL_NODE = config.max_node_id  # reserved: no live generator may use it

db = sqlite3.connect(":memory:")
db.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, created_at TEXT, snowflake_id INTEGER)")
db.execute("CREATE TABLE order_items (id INTEGER PRIMARY KEY, order_id INTEGER, order_snowflake_id INTEGER)")
db.executemany(
    "INSERT INTO orders (id, created_at) VALUES (?, ?)",
    [(1, "2025-01-01 10:00:00"), (2, "2025-01-01 10:00:00"), (3, "2025-01-01 10:00:00"), (4, "2025-01-02 09:30:00")],
)
db.executemany("INSERT INTO order_items (order_id) VALUES (?)", [(1,), (1,), (3,)])

# Backfill in time order (created_at, then the old key), one batch at a time.
BATCH = 2  # use something like 10_000 on a real table
last_ms, sequence = None, 0  # outside the batch loop, so they carry over
while True:
    rows = db.execute(
        "SELECT id, created_at FROM orders WHERE snowflake_id IS NULL "
        "ORDER BY created_at, id LIMIT ?",
        (BATCH,),
    ).fetchall()
    if not rows:
        break
    for old_id, created_at in rows:
        ms = int(datetime.fromisoformat(created_at).replace(tzinfo=timezone.utc).timestamp() * 1000)
        sequence = sequence + 1 if ms == last_ms else 0
        last_ms = ms
        new_id = config.compose(timestamp_ms=ms, node_id=BACKFILL_NODE, sequence=sequence)
        db.execute("UPDATE orders SET snowflake_id = ? WHERE id = ?", (new_id, old_id))
    db.commit()

ids = [row[0] for row in db.execute("SELECT snowflake_id FROM orders ORDER BY id")]
assert ids == sorted(ids) and len(set(ids)) == 4  # old rows keep their time order

# Live IDs come from another node (0 here), so they cannot collide with the backfill.
live = SnowflakeGenerator(config, worker_ids=0).next_id()
assert live not in ids
```

On a real table, commit one batch per transaction (for example 10,000 rows). If the job can
stop and restart, save `last_ms` and `sequence` in the same transaction as the batch and load
them when it starts.

## 4. Write both columns

Deploy the application so every new row gets a Snowflake ID in `snowflake_id`
(and still gets its old key). Then run the backfill once more for the rows created while
you deployed: `WHERE snowflake_id IS NULL`. Some of those rows can be as old as rows already
done, so give this run its own reserved node ID (`config.max_node_id - 1`). When nothing is
left, add the constraints:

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

When nothing reads the old key any more, swap in one short transaction. Drop the old foreign
keys first: `orders_pkey` cannot be dropped while `order_items.order_id` still references it.

```sql
BEGIN;
ALTER TABLE order_items DROP CONSTRAINT order_items_order_id_fkey;  -- every old foreign key
ALTER TABLE orders DROP CONSTRAINT orders_pkey;
ALTER TABLE orders ADD PRIMARY KEY USING INDEX orders_snowflake_id_key;
COMMIT;
```

Keep the old column for a release or two (rename it to `legacy_id`) so you can roll back and
so old links and logs still resolve. Drop it when you are sure.

If the old key was a UUID that appears in public URLs or other systems' data, keep it as a
unique column. The Snowflake ID replaces it as the primary key, not as the public identifier.

## Pitfalls

- **Collisions with live IDs.** Use a reserved node ID for the backfill (step 3) and never
  let a live generator use it: lease providers need `target="worker"`, because their default,
  `"combined"`, hands out node IDs too. Do not reserve a worker ID: lease providers can hand out
  any of them.
- **Epoch before the oldest row.** `compose()` raises `ConfigError` for a time before the
  epoch. Choose `epoch_ms` first (step 1) and never change it after IDs exist.
- **More than 4096 old rows in one millisecond.** The sequence runs out in the default layout.
  This happens with bulk imports stamped with one timestamp. Spread them by one millisecond
  each, or accept that those rows share a time and use the worker field too.
- **JSON numbers.** A 63-bit ID does not survive `JSON.parse` in browsers and Node.js, which
  round it to a float. Send IDs to clients as strings (see [Encodings](encodings.md) for
  shorter forms), and read them back as strings.
- **Indexes while you backfill.** Build the unique index after the backfill, not before: it
  is faster and the writes are not slowed.
