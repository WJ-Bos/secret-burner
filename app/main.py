"""Burn-after-reading secrets.

POST a secret and get back a link. The first person to open that link gets the
secret, and it is deleted in the same moment. Anyone who opens it after that
gets a 404. Secrets also expire on their own if nobody ever reads them.

Everything lives in one SQLite file, so there is nothing to run alongside this.
"""

import secrets as secrets_module
import sqlite3
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

# The SQLite file. Tests point this somewhere temporary.
DB = "secrets.db"

MAX_LIFETIME_SECONDS = 7 * 24 * 3600  # a week


def now() -> datetime:
    """Current time, always in UTC so comparisons never depend on the server's timezone."""
    return datetime.now(UTC)


def connect() -> sqlite3.Connection:
    """Open the database. row_factory lets us read columns by name."""
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn


def setup() -> None:
    """Create the table if it isn't there yet. Safe to run every startup."""
    with connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS secrets (
                id         TEXT PRIMARY KEY,
                secret     TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
            """
        )


app = FastAPI(
    title="Burn After Reading",
    version="1.0.0",
    summary="Share a secret through a link that works exactly once.",
)

setup()


class NewSecret(BaseModel):
    secret: str = Field(min_length=1, max_length=10_000)
    expires_in: int = Field(
        default=3600,
        gt=0,
        le=MAX_LIFETIME_SECONDS,
        description="Seconds until the secret expires if nobody reads it.",
    )


@app.post("/secrets", status_code=201)
def create_secret(body: NewSecret) -> dict:
    """Store a secret and return the one-time link to it."""
    # The id IS the password -- anyone holding the link can read the secret.
    # token_urlsafe is a cryptographically secure random source, so ids cannot
    # be guessed or walked through one by one.
    secret_id = secrets_module.token_urlsafe(16)
    expires_at = now() + timedelta(seconds=body.expires_in)

    with connect() as conn:
        conn.execute(
            "INSERT INTO secrets (id, secret, expires_at) VALUES (?, ?, ?)",
            (secret_id, body.secret, expires_at.isoformat()),
        )

    return {
        "id": secret_id,
        "url": f"/secrets/{secret_id}",
        "expires_at": expires_at.isoformat(),
    }


@app.get("/secrets/{secret_id}")
def read_secret(secret_id: str) -> dict:
    """Read a secret, destroying it on the way out."""
    with connect() as conn:
        # Tidy up anything that expired before we look, so an expired secret is
        # never returned even if nobody has asked for it since.
        conn.execute("DELETE FROM secrets WHERE expires_at <= ?", (now().isoformat(),))

        # One statement that deletes the row and hands back what it deleted.
        # Doing it in a single statement is what makes this safe: if two people
        # open the link at the same instant, exactly one of them gets the
        # secret. A SELECT followed by a DELETE could serve both.
        row = conn.execute(
            "DELETE FROM secrets WHERE id = ? RETURNING secret", (secret_id,)
        ).fetchone()

    if row is None:
        # Already read, expired, or never existed. All the same answer on
        # purpose -- saying which would leak whether a secret was ever here.
        raise HTTPException(status_code=404, detail="this secret is gone")

    return {"secret": row["secret"]}


@app.get("/health")
def health() -> dict:
    """Liveness check, plus how many secrets are currently waiting to be read."""
    with connect() as conn:
        waiting = conn.execute("SELECT COUNT(*) AS n FROM secrets").fetchone()["n"]
    return {"status": "ok", "waiting": waiting}
