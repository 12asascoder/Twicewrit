import pytest
from fastapi.testclient import TestClient

import localauth
from localauth import app as service

PASSWORD = "correct horse battery"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TW_AUTH_DIR", str(tmp_path))
    monkeypatch.setenv("TW_DEMO", "1")
    service._failures.clear()
    return TestClient(service.app)


def test_signup_and_login_give_a_token_the_platform_accepts(client):
    body = {"email": "New@Example.com", "password": PASSWORD, "name": "New"}
    first = client.post("/signup", json=body)
    assert first.status_code == 201
    again = client.post("/login", json={"email": "new@example.com", "password": PASSWORD})
    assert localauth.decode(first.json()["token"])["sub"] == localauth.decode(again.json()["token"])["sub"]
    assert client.post("/signup", json=body).status_code == 409
    assert PASSWORD.encode() not in (localauth.home() / "accounts.db").read_bytes()
    assert (localauth.home() / "signing.key").stat().st_mode & 0o777 == 0o600


def test_wrong_passwords_lock_the_account_for_a_while(client):
    client.post("/signup", json={"email": "a@example.com", "password": PASSWORD})
    codes = [client.post("/login", json={"email": "a@example.com", "password": "nope"}).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]
    assert client.post("/login", json={"email": "a@example.com", "password": PASSWORD}).status_code == 429


def test_demo_account_is_the_only_holder_of_sample_data(client, monkeypatch):
    assert localauth.decode(client.post("/demo").json()["token"])["sub"] == service.DEMO[0]
    assert client.post("/signup", json={"email": service.DEMO[1], "password": PASSWORD}).status_code == 409
    mine = client.post("/signup", json={"email": "b@example.com", "password": PASSWORD}).json()["token"]
    assert localauth.decode(mine)["sub"] != service.DEMO[0]
    monkeypatch.setenv("TW_DEMO", "0")
    assert client.post("/demo").status_code == 404
