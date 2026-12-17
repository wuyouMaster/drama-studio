from app.db import engine


def test_compose_connection(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("POSTGRES_HOST", "db")
    monkeypatch.setenv("POSTGRES_DB", "studio")
    monkeypatch.setenv("POSTGRES_USER", "studio")
    monkeypatch.setenv("POSTGRES_PORT", "5432")
    monkeypatch.setenv("POSTGRES_PASSWORD", "test@:/?#%+")
    # Leave the running test database and the application's engine cache untouched.
    connection = engine.__wrapped__()
    try:
        url = connection.url
        assert (url.host, url.port, url.username, url.database) == ("db", 5432, "studio", "studio")
        assert url.password == "test@:/?#%+"
        assert url.drivername == "postgresql+psycopg"
    finally:
        connection.dispose()
