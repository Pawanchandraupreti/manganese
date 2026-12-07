"""Deployment proxy regression checks that do not require a Docker daemon."""

from pathlib import Path


def test_nginx_api_proxy_supports_workflow_websocket_upgrade():
    nginx_config = Path(__file__).resolve().parents[2] / "frontend" / "nginx.conf"
    source = nginx_config.read_text(encoding="utf-8")
    api_location = source.split("location /api/ {", maxsplit=1)[1].split("\n    }", maxsplit=1)[0]
    assert "map $http_upgrade $connection_upgrade" in source
    assert "proxy_http_version 1.1;" in api_location
    assert "proxy_set_header Upgrade $http_upgrade;" in api_location
    assert "proxy_set_header Connection $connection_upgrade;" in api_location


def test_nginx_access_log_omits_query_string_tokens():
    nginx_config = Path(__file__).resolve().parents[2] / "frontend" / "nginx.conf"
    source = nginx_config.read_text(encoding="utf-8")
    log_format = source.split("log_format safe", maxsplit=1)[1].split(";", maxsplit=1)[0]
    assert "$request_method $uri $server_protocol" in log_format
    assert "$request_uri" not in log_format
    assert 'access_log /var/log/nginx/access.log safe;' in source
