# Burn After Reading

Share a password or a key through a link that works exactly once. The first
person to open it gets the secret; it is deleted the moment they do. Anyone who
opens the link after that gets a 404, and secrets nobody reads expire on their
own.

```bash
curl -X POST localhost:8000/secrets \
  -H 'content-type: application/json' \
  -d '{"secret": "hunter2", "expires_in": 600}'
```

```json
{"id": "kJ2n8QpX...", "url": "/secrets/kJ2n8QpX...", "expires_at": "..."}
```

Open that URL and you get `{"secret": "hunter2"}`. Open it a second time and
it's gone.

## Running it

```bash
python -m venv .venv
.venv\Scripts\activate          # source .venv/bin/activate on macOS/Linux
pip install -e ".[dev]"
uvicorn app.main:app --reload
pytest
```

Then open <http://localhost:8000/docs> to click through the endpoints in your
browser — no curl needed.

## Endpoints

| | |
|---|---|
| `POST /secrets` | Store a secret. Returns its one-time link. |
| `GET /secrets/{id}` | Read the secret and destroy it. `404` if it's already gone. |
| `GET /health` | Liveness, plus how many secrets are waiting to be read. |

## How it works

It's a single SQLite table holding an id, the secret, and an expiry time. The
whole app is about 100 lines in `app/main.py`.

Two decisions are worth pointing out.

**The read and the delete are one statement.**

```python
row = conn.execute(
    "DELETE FROM secrets WHERE id = ? RETURNING secret", (secret_id,)
).fetchone()
```

`DELETE ... RETURNING` removes the row and hands back what it removed. Doing it
as a `SELECT` followed by a `DELETE` would leave a gap between the two where a
second reader could slip in and read the same secret before it was deleted. One
statement leaves no gap.

**The id is the password.** There's no login — anyone holding the link can read
the secret, so the id has to be impossible to guess. It comes from
`secrets.token_urlsafe(16)`, which is a cryptographically secure random source,
not `random`. A sequential or short id would let someone walk through other
people's secrets.

A missing secret, an already-read secret, and an expired secret all return the
same 404, on purpose. Different messages would tell a stranger whether a secret
had ever been there.

## Limits worth knowing

- **Secrets are stored in plain text.** The server can read anything it holds.
  The real fix is to encrypt in the browser and keep the key in the URL fragment
  (the part after `#`), which is never sent to the server — so the server stores
  ciphertext it cannot decrypt. That's the natural next version.
- **No rate limiting.** Ids are long enough that guessing is impractical, but
  there's nothing stopping someone from trying.
- **One SQLite file, one machine.** Fine for this; it would need a real database
  to run more than one copy.
