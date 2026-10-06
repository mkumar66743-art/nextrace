import pytest

from app import create_app


@pytest.fixture()
def app(tmp_path):
    db_path = tmp_path / "test.db"
    return create_app(testing=True, db_path=str(db_path))


@pytest.fixture()
def client(app):
    return app.test_client()
