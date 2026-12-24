from server import selfcheck

LSOF = """COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME
node 1 u 1u IPv6 0x1 0t0 TCP *:3000 (LISTEN)
python 2 u 1u IPv4 0x2 0t0 TCP 127.0.0.1:8000 (LISTEN)
pg 3 u 1u IPv6 0x3 0t0 TCP [::1]:5433 (LISTEN)
other 4 u 1u IPv4 0x4 0t0 TCP *:9999 (LISTEN)
python 5 u 1u IPv4 0x5 0t0 TCP 192.168.1.5:8098 (LISTEN)
"""


def test_only_our_services_open_to_the_network_are_reported():
    assert sorted(f[0] for f in selfcheck.exposed_ports(LSOF)) == ["security:port:3000", "security:port:8098"]


def test_readable_keys_and_served_secrets_are_reported(tmp_path):
    (tmp_path / "web" / "public").mkdir(parents=True)
    (tmp_path / "web" / "public" / ".env").write_text("A=1")
    (tmp_path / "web" / "public" / "logo.png").write_text("x")
    env = tmp_path / ".env"
    env.write_text("A=1")
    env.chmod(0o644)
    found = {f[0]: f[2] for f in selfcheck.loose_files(tmp_path)}
    assert found == {"security:mode:.env": "medium", "security:public:.env": "critical"}
    env.chmod(0o600)
    assert [f[0] for f in selfcheck.loose_files(tmp_path)] == ["security:public:.env"]


def test_machine_checks_are_opt_in_and_never_in_production(monkeypatch):
    monkeypatch.delenv("TW_HOST_CHECKS", raising=False)
    assert selfcheck.host() == []
    monkeypatch.setenv("TW_HOST_CHECKS", "1")
    monkeypatch.setenv("TW_ENV", "production")
    assert selfcheck.host() == []
