"""AEGIS: decisions, decoy isolation, the gateway, and the control plane on real Postgres."""

from __future__ import annotations

import http.client
import io
import time
from typing import Any

import pytest

from aegis import policy
from aegis.decoys import ROOT, SANDBOX, Pool
from aegis.gateway import AegisGate, route
from firewall import decoy
from firewall.gate import make_server
from tests.test_firewall import REAL, App, reached, serve
from tests.test_platform import ALEX, ISHA, NORTH, SAM, api, as_, database, db, url  # noqa: F401  (fixtures)

needs_sandbox = pytest.mark.skipif(not SANDBOX, reason="isolation can only be enforced with macOS sandbox-exec")
ENFORCE = policy.validate({"mode": "enforce", "rate_per_minute": 1000})


def decide(signals: list[str], **kw: Any) -> dict[str, Any]:
    args = {"method": "GET", "path": "/a", "credentials": False, **kw}
    return policy.decide(args.pop("config", ENFORCE), signals, **args)


def test_bands_and_who_may_reach_a_decoy() -> None:
    assert decide([])["action"] == "ALLOW"
    assert decide(["attack"])["destination"] == "decoy"
    for unsafe in ({"method": "POST"}, {"credentials": True}, {"path": "/api/login"}):
        assert decide(["attack"], **unsafe)["destination"] == "none"
    assert decide(["attack"], credentials=True)["action"] == "REAUTHENTICATE"
    assert decide(["honeytoken"])["action"] == "DENY"
    assert decide(["guessing"])["action"] == "CHALLENGE"
    assert decide([], history=80)["reasons"] == ["history"]
    assert decide([], blocked=True)["action"] == "DENY"


def test_monitor_mode_never_interferes() -> None:
    d = decide(["honeytoken"], config=policy.validate({}))
    assert d["destination"] == "origin" and not d["enforced"]


def test_rules_only_tighten_and_exclusions_expire() -> None:
    rule = {"name": "admin", "path_prefix": "/admin", "action": "DENY"}
    config = policy.validate({"mode": "enforce", "rules": [rule]})
    assert decide([], config=config, path="/admin/x")["action"] == "DENY"
    exclusion = {"signal": "attack", "path_prefix": "/search", "expires": "2000-01-01"}
    expired = policy.validate({"mode": "enforce", "exclusions": [exclusion]})
    assert decide(["attack"], config=expired, path="/search")["score"] == 80
    live = policy.validate({"mode": "enforce", "exclusions": [{**exclusion, "expires": "2999-01-01"}]})
    assert decide(["attack"], config=live, path="/search")["action"] == "ALLOW"
    assert decide(["attack"], config=live, path="/other")["score"] == 80


@pytest.mark.parametrize("bad", [
    {"mode": "off"}, {"bands": {"monitor": 50, "verify": 40, "isolate": 75, "deny": 90}}, {"rate_per_minute": 0},
    {"rotation": {"interval_seconds": 1}}, {"rules": [{"name": "x", "path_prefix": "/", "action": "ALLOW"}]},
    {"exclusions": [{"signal": "honeytoken", "path_prefix": "/", "expires": "2999-01-01"}]}, {"surprise": 1},
])
def test_invalid_policy_is_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        policy.validate(bad)


def test_recorded_routes_carry_no_identifiers() -> None:
    assert route("/users/42/files/9f8e7d6c5b4a39281706aabbccdd") == "/users/:id/files/:id"


def gateway(pool: Pool) -> tuple[AegisGate, Any]:
    gate = AegisGate("aegis_test", pool)
    gate.log = io.StringIO()
    assert gate.apply({"version": 1, "config": ENFORCE})
    upstream = __import__("http.server").server.ThreadingHTTPServer(("127.0.0.1", 0), App)
    server = make_server(("127.0.0.1", 0), f"http://127.0.0.1:{serve(upstream)}", gate, trust_proxy=True, log=io.StringIO())
    port = serve(server)

    def call(path: str, client: str = "203.0.113.5", headers: dict[str, str] | None = None) -> tuple[int, bytes, Any]:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", path, headers={"X-Forwarded-For": client, **(headers or {})})
        r = c.getresponse()
        return r.status, r.read(), r

    return gate, call


def test_without_a_verified_decoy_the_answer_is_no_never_the_real_app() -> None:
    reached.clear()
    gate, call = gateway(Pool([]))  # never started
    status, body, _ = call("/.env")
    assert status == 403 and REAL not in body and not reached
    assert gate.queue[-1]["reasons"][-1] == "decoy_unavailable"


def test_bad_config_keeps_the_last_good_one_and_cache_survives(tmp_path) -> None:
    gate = AegisGate("aegis_test", Pool([]), cache=tmp_path / "c.json")
    assert gate.apply({"version": 3, "config": ENFORCE})
    assert not gate.apply({"version": 4, "config": {"mode": "off"}})
    assert gate.version == 3
    assert AegisGate("aegis_test", Pool([]), cache=tmp_path / "c.json").version == 3


@needs_sandbox
def test_decoys_cannot_reach_anything_and_rotation_keeps_real_traffic_flowing() -> None:
    reached.clear()
    target = __import__("http.server").server.ThreadingHTTPServer(("127.0.0.1", 0), App)
    port = serve(target)  # something that is definitely listening
    pool = Pool([f"127.0.0.1:{port}", "1.1.1.1:443", "169.254.169.254:80", f"file:{ROOT / 'README.md'}"], size=2)
    try:
        pool.start(wait=15)
        assert [i["state"] for i in pool.status()["instances"]].count("ACTIVE") == 1
        gate, call = gateway(pool)
        status, body, response = call("/.env", headers={"User-Agent": "x"})
        assert status == 200 and REAL not in body and not reached
        assert response.getheader("Set-Cookie") is None
        before = pool.active
        assert pool.rotate() and pool.active is not before
        assert call("/api/ok", client="198.51.100.7")[1] == REAL
        # a dead instance is replaced, and a failed rotation keeps the healthy one
        before.destroy()
        assert not pool.rotate() and pool.active.state == "READY"
        pool.heal()
        time.sleep(1)
        assert pool.rotate()
    finally:
        pool.stop()


def test_a_client_that_uses_the_decoy_key_is_denied() -> None:
    pool = Pool([])
    gate, call = gateway(pool)
    status, _, _ = call("/x", headers={"Authorization": f"Bearer {decoy.honeytoken(pool.secret, '203.0.113.5')}"})
    assert status == 403 and gate.queue[-1]["score"] == 95


# ---- control plane


def test_control_plane_end_to_end(api) -> None:  # noqa: F811
    made = api.post(url("/aegis/apps"), headers=as_(ALEX), json={"name": "Shop", "origin_url": "http://127.0.0.1:1"})
    assert made.status_code == 201, made.text
    app_id, key = made.json()["id"], {"Authorization": f"Bearer {made.json()['gateway_key']}"}
    assert api.get("/aegis/gateway/config", headers=key).json()["config"]["mode"] == "monitor"
    assert api.get("/aegis/gateway/config", headers={"Authorization": "Bearer aegis_wrong"}).status_code == 401

    event = {"decision": "d1", "ts": time.time(), "client": "c1", "method": "GET", "route": "/.env", "score": 80, "action": "DECOY",
             "enforced": True, "destination": "decoy", "reasons": ["trap"], "signals": ["trap"]}
    batch = {"events": [event], "status": {"epoch": 1}}
    assert api.post("/aegis/gateway/events", headers=key, json=batch).json() == {"stored": 1}
    assert api.post("/aegis/gateway/events", headers=key, json=batch).json() == {"stored": 0}
    (incident,) = api.get(url("/aegis/incidents"), headers=as_(SAM)).status_code == 200 and api.get(url("/aegis/incidents"), headers=as_(ALEX)).json()
    assert incident["events"] == 1

    act = url(f"/aegis/incidents/{incident['id']}")
    assert api.post(act, headers=as_(SAM), json={"action": "block"}).status_code == 403  # IT managers watch, admins act
    assert api.post(act, headers=as_(ALEX), json={"action": "block", "minutes": 5}).status_code == 200
    assert api.get("/aegis/gateway/config", headers=key).json()["blocks"][0]["client"] == "c1"

    draft = {"config": {"mode": "enforce", "bands": {"monitor": 25, "verify": 50, "isolate": 85, "deny": 90}}}
    assert api.post(url(f"/aegis/apps/{app_id}/simulate"), headers=as_(ALEX), json=draft).json()["changed"] == 1
    assert api.put(url(f"/aegis/apps/{app_id}/policy"), headers=as_(ALEX), json=draft).json() == {"version": 2}
    assert api.put(url(f"/aegis/apps/{app_id}/policy"), headers=as_(ALEX), json={"config": {"mode": "off"}}).status_code == 422
    assert api.post(url(f"/aegis/apps/{app_id}/rollback/1"), headers=as_(ALEX)).json() == {"version": 3}
    assert api.get("/aegis/gateway/config", headers=key).json()["config"]["mode"] == "monitor"

    # other companies and ordinary employees see nothing
    assert api.get(url("/aegis/overview"), headers=as_(ISHA)).status_code == 403
    assert api.get(url("/aegis/overview"), headers=as_("00000000-0000-4000-8000-000000000099")).status_code == 404
    assert api.get(url("/aegis/apps", NORTH), headers=as_("00000000-0000-4000-8000-000000000002")).json() == []
    assert api.get(url(f"/aegis/apps/{app_id}/versions", NORTH), headers=as_("00000000-0000-4000-8000-000000000002")).json() == []

    assert api.delete(url(f"/aegis/apps/{app_id}"), headers=as_(ALEX)).status_code == 200
    assert api.get("/aegis/gateway/config", headers=key).status_code == 401
