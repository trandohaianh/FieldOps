"""Operational contracts: resource ownership, secret loading and production Compose/gateway boundaries."""

import importlib
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import yaml

import rag.cache as cache

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy/production"


def _import_deploy(name, root=DEPLOY):
    """Import module trong deploy/production mà không ghi __pycache__ cạnh mã được mount vào container."""
    old_flag = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root))
    try:
        return importlib.import_module(name)
    finally:
        sys.path.remove(str(root))
        sys.dont_write_bytecode = old_flag


load_secret_files = _import_deploy("runtime.exec_service").load_secret_files

# Stack production chỉ chạy FieldOps. Thêm dịch vụ mới thì sửa danh sách này có chủ đích.
FIELDOPS_SERVICES = {
    "init-volumes",
    "redis-rag",
    "postgres-rag",
    "rag-backend",
    "rag-pipeline",
    "rag-frontend",
    "gateway",
    "certbot",
}
# Module trong deploy/production/runtime mà docker-compose.yml thật sự gọi.
RUNTIME_MODULES = {"__init__.py", "exec_service.py"}


def _compose():
    return yaml.safe_load((DEPLOY / "docker-compose.yml").read_text(encoding="utf-8"))


def test_cache_failed_ping_closes_client_and_pool_and_has_cooldown(monkeypatch):
    import redis

    events = []
    pool = SimpleNamespace(disconnect=lambda: events.append("pool"))

    class Client:
        def ping(self):
            raise redis.ConnectionError("private URL must not leak")

        def close(self):
            events.append("client")

    factory = Mock(return_value=pool)
    monkeypatch.setattr(cache, "REDIS_URL", "redis://example")
    monkeypatch.setattr(cache, "_client", None)
    monkeypatch.setattr(cache, "_pool", None)
    monkeypatch.setattr(cache, "_retry_after", 0.0)
    monkeypatch.setattr(redis.ConnectionPool, "from_url", factory)
    monkeypatch.setattr(redis, "Redis", lambda **k: Client())
    assert cache._redis() is None and cache._redis() is None
    assert events == ["client", "pool"] and factory.call_count == 1


def test_cache_shutdown_is_idempotent_and_disconnects_even_if_client_close_fails(monkeypatch):
    events = []

    class Client:
        def close(self):
            events.append("client")
            raise OSError("fail")

    monkeypatch.setattr(cache, "_client", Client())
    monkeypatch.setattr(cache, "_pool", SimpleNamespace(disconnect=lambda: events.append("pool")))
    with pytest.raises(OSError):
        cache.close_cache()
    cache.close_cache()
    assert events == ["client", "pool"] and cache._client is None


def test_secret_files_override_ambient_env_without_logging_values(tmp_path):
    secret = tmp_path / "key"
    secret.write_text("private-value\n", encoding="utf-8")
    env = {"KEY": "stale", "KEY_FILE": str(secret)}
    load_secret_files(env)
    assert env["KEY"] == "private-value"
    secret.write_bytes(b"\xef\xbb\xbfprivate-value\n")
    load_secret_files(env)
    assert env["KEY"] == "private-value"
    secret.write_text("bad\nmultiline", encoding="utf-8")
    with pytest.raises(RuntimeError, match="KEY"):
        load_secret_files(env)


def test_production_stack_runs_only_fieldops_services():
    assert set(_compose()["services"]) == FIELDOPS_SERVICES


def test_importing_deploy_modules_leaves_no_bytecode_next_to_them(tmp_path, monkeypatch):
    """Chạy pytest thiếu -B từng để lại __pycache__ trong runtime/, thư mục được mount vào container."""
    (tmp_path / "pyc_probe_mod.py").write_text("VALUE = 1\n", encoding="utf-8")
    monkeypatch.setattr(sys, "dont_write_bytecode", False)
    try:
        assert _import_deploy("pyc_probe_mod", root=tmp_path).VALUE == 1
    finally:
        sys.modules.pop("pyc_probe_mod", None)
    assert not (tmp_path / "__pycache__").exists()
    assert sys.dont_write_bytecode is False and str(tmp_path) not in sys.path


def test_runtime_package_holds_only_modules_the_stack_runs():
    """runtime/ được mount vào container: module không ai gọi là mã chết đi theo ảnh chạy thật."""
    modules = {p.name for p in (DEPLOY / "runtime").glob("*.py")}
    assert modules == RUNTIME_MODULES
    compose_text = (DEPLOY / "docker-compose.yml").read_text(encoding="utf-8")
    for name in RUNTIME_MODULES - {"__init__.py"}:
        assert f"/opt/runtime/{name}" in compose_text, name


def test_compose_only_gateway_publishes_and_workers_are_isolated():
    c = _compose()
    assert {k: v["ports"] for k, v in c["services"].items() if v.get("ports")} == {"gateway": ["80:80", "443:443"]}
    for name in ["rag_data_net", "rag_edge"]:
        assert c["networks"][name]["internal"] is True
    for name in ["postgres-rag", "redis-rag"]:
        assert c["services"][name]["networks"] == ["rag_data_net"], name
    pipeline = c["services"]["rag-pipeline"]
    assert pipeline["mem_limit"] and not any("edge" in n for n in pipeline["networks"])
    assert set(c["services"]["gateway"]["networks"]) <= {"ingress", "rag_edge"}


def test_every_service_drops_privileges_and_only_the_database_has_a_writable_root():
    for name, service in _compose()["services"].items():
        assert "no-new-privileges:true" in service["security_opt"], name
        if name == "postgres-rag":
            continue  # Entrypoint PostgreSQL khởi tạo thư mục dữ liệu bằng root rồi mới hạ quyền.
        assert service["read_only"] is True and service["cap_drop"] == ["ALL"], name


def test_bootstrap_generates_exactly_the_secret_files_the_stack_declares(tmp_path):
    """Thiếu file thì stack không lên; thừa file là bí mật sinh ra mà không dịch vụ nào dùng."""
    bootstrap_local = _import_deploy("bootstrap_local")
    shutil.copy(DEPLOY / ".env.example", tmp_path / ".env.example")
    bootstrap_local.bootstrap(tmp_path)
    c = _compose()
    used = {s if isinstance(s, str) else s["source"] for svc in c["services"].values() for s in svc.get("secrets", [])}
    assert used == set(c["secrets"])
    assert {p.name for p in (tmp_path / "secrets").iterdir()} == {Path(s["file"]).name for s in c["secrets"].values()}


def test_nginx_does_not_log_queries_and_streaming_has_no_buffer():
    text = (DEPLOY / "nginx/nginx.conf").read_text(encoding="utf-8")
    assert '"uri":"$uri"' in text and '"uri":"$request_uri"' not in text
    assert "proxy_buffering off;" in text and "gzip off;" in text
    assert "ssl_protocols TLSv1.2 TLSv1.3;" in text and "ssl_reject_handshake on;" in text


def test_gateway_ip_is_outside_automatic_pool_and_ca_keys_are_not_mounted():
    import ipaddress

    c = _compose()
    gateway = c["services"]["gateway"]
    for name, item in gateway["networks"].items():
        if "ipv4_address" in item:
            config = c["networks"][name]["ipam"]["config"][0]
            assert ipaddress.ip_address(item["ipv4_address"]) not in ipaddress.ip_network(config["ip_range"])
    assert "./tls:/etc/nginx/tls:ro" not in gateway["volumes"]
    assert not any(v.startswith("letsencrypt:") for v in gateway["volumes"])
    assert gateway["healthcheck"]["test"][-1] == "http://127.0.0.1:8080/health"
    assert not any("ca_key" in str(s) for svc in c["services"].values() for s in svc.get("secrets", []))
