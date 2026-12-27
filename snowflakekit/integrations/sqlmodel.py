"""SQLModel field helper for Snowflake primary keys (extra ``[sqlmodel]``).

Example:
    >>> class Order(SQLModel, table=True):  # doctest: +SKIP
    ...     id: int = snowflake_field()

With no generator, the default looks one up in :mod:`snowflakekit.registry`
when a model instance is created without an explicit ID. Pass a generator
object or a registry name to choose one.
"""

from typing import Any

from ..errors import MissingExtraError

try:
    from sqlalchemy import BigInteger
    from sqlmodel import Field
except ImportError as exc:  # pragma: no cover - exercised only without the extra
    raise MissingExtraError("sqlmodel", "sqlmodel") from exc

from ..runtime.generator import SnowflakeGenerator
from .sqlalchemy import _default

__all__ = ["snowflake_field"]


def snowflake_field(gen: SnowflakeGenerator | str | None = None) -> Any:
    """Return a SQLModel ``Field`` with a ``BigInteger`` Snowflake primary key.

    A new ID is generated when a model instance is created without an
    explicit ID.

    Args:
        gen: A generator object, a registry name, or ``None`` for the
            registry default.

    Raises:
        ConfigError: The layout is wider than 63 bits and does not fit BIGINT.
    """
    return Field(
        default_factory=_default(gen),
        primary_key=True,
        sa_type=BigInteger,
    )
