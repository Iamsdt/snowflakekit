"""Tests for the SQLModel field helper."""

import pytest

pytest.importorskip("sqlmodel")

from sqlalchemy import BigInteger, Column
from sqlmodel import SQLModel

from snowflakekit import (
    ConfigError,
    SnowflakeConfig,
    SnowflakeGenerator,
    reset_generators,
    set_default_generator,
)
from snowflakekit.core.info import parse_with
from snowflakekit.integrations.sqlmodel import snowflake_field


@pytest.fixture(autouse=True)
def _clean():
    reset_generators()
    yield
    reset_generators()


def _gen() -> SnowflakeGenerator:
    return SnowflakeGenerator(SnowflakeConfig(), worker_ids=1)


def test_field_generates_increasing_ids() -> None:
    gen = _gen()

    class Item(SQLModel, table=True):
        __tablename__ = "items"
        id: int = snowflake_field(gen)

    ids = [Item().id for _ in range(20)]

    assert len(set(ids)) == 20
    assert ids == sorted(ids)
    assert all(parse_with(gen.config, i).worker_id == 1 for i in ids)


def test_field_shape() -> None:
    class ShapeItem(SQLModel, table=True):
        id: int = snowflake_field(_gen())

    col = ShapeItem.metadata.tables[ShapeItem.__tablename__].c.id

    assert isinstance(col, Column)
    assert isinstance(col.type, BigInteger)
    assert col.primary_key


def test_wide_layout_rejected() -> None:
    cfg = SnowflakeConfig(
        time_bits=41, node_bits=10, worker_bits=10, sequence_bits=4, signed=False
    )
    gen = SnowflakeGenerator(cfg, worker_ids=1)
    assert gen.config.total_bits > 63
    with pytest.raises(ConfigError, match="does not fit BIGINT"):
        snowflake_field(gen)


def _make_model(gen: SnowflakeGenerator | str | None = None):
    class Item(SQLModel):
        id: int = snowflake_field(gen)

    return Item


def test_registered_after_declaration() -> None:
    item = _make_model()
    with SnowflakeGenerator(worker_ids=3) as gen:
        set_default_generator(gen)
        ids = [item().id for _ in range(3)]
        assert {gen.parse(i).worker_id for i in ids} == {3}


def test_named_generator() -> None:
    item = _make_model("orders")
    with SnowflakeGenerator(worker_ids=5) as gen:
        set_default_generator(gen, name="orders")
        ids = [item().id for _ in range(5)]
        assert {gen.parse(i).worker_id for i in ids} == {5}


def test_wide_layout_checked_on_resolve() -> None:
    item = _make_model()
    cfg = SnowflakeConfig(
        time_bits=41, node_bits=10, worker_bits=10, sequence_bits=4, signed=False
    )
    with SnowflakeGenerator(cfg, worker_ids=1) as gen:
        set_default_generator(gen)
        with pytest.raises(ConfigError, match="does not fit BIGINT"):
            item()
