"""Tests for the secret store.

Each test gets a fresh database in a temporary folder, so tests never see each
other's secrets and nothing touches the real secrets.db.
"""

import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture
def client(tmp_path):
    main.DB = str(tmp_path / "test.db")
    main.setup()
    return TestClient(main.app)


def create(client, secret="hunter2", **extra):
    """Helper: store a secret and hand back its id."""
    response = client.post("/secrets", json={"secret": secret, **extra})
    assert response.status_code == 201
    return response.json()["id"]


def test_a_secret_can_be_read_once(client):
    secret_id = create(client, "the eagle lands at dawn")

    response = client.get(f"/secrets/{secret_id}")

    assert response.status_code == 200
    assert response.json()["secret"] == "the eagle lands at dawn"


def test_reading_a_secret_burns_it(client):
    secret_id = create(client)

    assert client.get(f"/secrets/{secret_id}").status_code == 200
    assert client.get(f"/secrets/{secret_id}").status_code == 404


def test_unknown_id_is_a_404(client):
    assert client.get("/secrets/never-existed").status_code == 404


def test_expired_secrets_are_gone(client):
    secret_id = create(client, expires_in=1)

    # Rather than sleeping, move the expiry into the past.
    with main.connect() as conn:
        conn.execute(
            "UPDATE secrets SET expires_at = ? WHERE id = ?",
            ("2000-01-01T00:00:00+00:00", secret_id),
        )

    assert client.get(f"/secrets/{secret_id}").status_code == 404


def test_secrets_are_independent(client):
    first = create(client, "one")
    second = create(client, "two")

    client.get(f"/secrets/{first}")

    assert client.get(f"/secrets/{second}").json()["secret"] == "two"


def test_ids_are_long_and_unique(client):
    ids = {create(client) for _ in range(50)}

    assert len(ids) == 50, "ids must not repeat"
    # Short ids could be guessed by brute force, since the id is the only thing
    # protecting the secret.
    assert all(len(i) >= 20 for i in ids)


@pytest.mark.parametrize(
    "payload",
    [
        {"secret": ""},
        {"secret": "ok", "expires_in": 0},
        {"secret": "ok", "expires_in": -5},
        {"secret": "ok", "expires_in": 999_999_999},
        {},
    ],
)
def test_invalid_payloads_are_rejected(client, payload):
    assert client.post("/secrets", json=payload).status_code == 422


def test_health_counts_unread_secrets(client):
    create(client)
    second = create(client)

    assert client.get("/health").json() == {"status": "ok", "waiting": 2}

    client.get(f"/secrets/{second}")

    assert client.get("/health").json() == {"status": "ok", "waiting": 1}
