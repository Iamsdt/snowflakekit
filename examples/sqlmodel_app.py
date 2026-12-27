"""SQLModel model with Snowflake primary keys."""

from sqlmodel import SQLModel

from snowflakekit import SnowflakeConfig, SnowflakeGenerator
from snowflakekit.integrations.sqlmodel import snowflake_field

gen = SnowflakeGenerator(SnowflakeConfig(), worker_ids=1)


class Item(SQLModel, table=True):
    """An item keyed by a Snowflake ID."""

    __tablename__ = "items"

    id: int = snowflake_field(gen)


if __name__ == "__main__":
    item = Item()
    print(item.id)

    col = Item.metadata.tables[Item.__tablename__].c.id
    print(col.type)
    print(col.primary_key)
