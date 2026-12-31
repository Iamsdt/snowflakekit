---
title: FAQ and troubleshooting
description: Common ID format, epoch, clock, layout and worker-ID problems in snowflakekit.
---

# FAQ and troubleshooting

This page collects problems people run into when storing, sending or parsing snowflakekit IDs. For generator behaviour, see the linked guides.

## Why do IDs look wrong in JavaScript or the browser?

A default snowflakekit ID is a 63-bit integer. JavaScript `Number` only preserves integers up to `2**53 - 1`, so `JSON.parse` can round a larger ID after it reaches the browser.

- Send IDs over JSON as strings instead of numbers.
- Use `SnowflakeIDStr` from the `pydantic` extra where an ID field is exposed to JSON.
- Store the ID in a database column that can hold the intended layout: a signed `BIGINT`, an unsigned or `NUMERIC` column, or text for wider layouts.
- If a JavaScript-safe ID is a hard requirement, use the `js_safe()` preset; see [Layouts and presets](layouts.md).

## `EpochInFutureError`: the epoch is in the future

`snowflakekit` reports this error when the current time is before the configured `epoch_ms`. Check:

- The host or application clock is correct.
- `epoch_ms` was not set to a future timestamp.
- Environment variables or a shared config module are not overriding the epoch.

## `TimeExhaustedError`: the time bits cannot represent the current time

This means the elapsed time since the epoch does not fit the time segment of the layout. A layout can be expired, too narrow, or configured with the wrong epoch.

Check the layout report with `describe()` and compare its `end_of_life` with your expected lifetime. If the layout is too short, choose a preset or custom layout with more time bits; see [Layouts and presets](layouts.md).

## The clock moved backwards

`clock_backwards` chooses how snowflakekit reacts when the wall clock steps behind the last issued time unit:

| Policy | Behaviour |
| --- | --- |
| `"wait"` (default) | Sleep until the clock catches up, if the gap is within `max_backwards_ms`; otherwise raise `ClockMovedBackwardsError`. |
| `"raise"` | Fail immediately on any backwards step and raise `ClockMovedBackwardsError`. |
| `"logical"` | Reuse the last time unit and continue the sequence; borrow up to `max_backwards_ms` of future time when the sequence is exhausted, then wait. |

See [Clocks, forks and fencing](clock-fork-fencing.md) for clock-skew handling, leases and fork rules.

## Can I decode an ID without knowing its layout?

No. An ID does not record its layout, epoch or time unit. Decoding with the wrong layout does not necessarily raise an error; it can return a plausible but incorrect timestamp, node, worker or sequence.

Keep the layout name and `epoch_ms` with the data, and parse an ID with the same config or preset that issued it. See [Layouts and presets](layouts.md) for decoding rules.

## `NoWorkerIdAvailableError`: every worker-ID slot is taken

Every provider raised this because all slots in its pool are occupied. Things to check:

- Fewer processes or generators are running than the configured slot capacity.
- Generators are closed or released after use so lease slots are returned.
- A stale lease record in the shared backend is not keeping a live slot occupied.
- The provider and slot capacity match your deployment scale.

See [Worker IDs](worker-ids.md) for choosing a static or lease provider.
