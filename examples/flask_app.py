"""Flask example: generator built at startup, registered as the default.

Run with ``flask --app examples.flask_app run`` (needs ``flask``).
"""

from __future__ import annotations

import atexit
import os

from flask import Flask, Response, jsonify

from snowflakekit import SnowflakeConfig, SnowflakeGenerator, set_default_generator


def create_app() -> Flask:
    """Create the app, build the generator, and close it on shutdown."""
    app = Flask(__name__)

    # Every process needs its own worker ID: set WORKER_ID per process, or
    # pass a lease provider (see docs/worker-ids.md).
    generator = SnowflakeGenerator(
        SnowflakeConfig.from_env(), worker_ids=int(os.environ.get("WORKER_ID", "0"))
    )
    set_default_generator(generator)
    app.extensions["snowflake_generator"] = generator
    atexit.register(generator.close)

    @app.post("/items")
    def create_item() -> tuple[Response, int]:
        """Return a fresh ID; JSON carries it as a string."""
        return jsonify({"id": str(generator.next_id())}), 201

    return app


app = create_app()
