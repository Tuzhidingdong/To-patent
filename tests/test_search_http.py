from modules.global_audit.searchers.http import (
    HttpResponse,
    HttpTransport,
    resolve_proxy,
    resolve_proxies,
)


def test_scheme_environment_and_universal_proxy_resolution():
    env = {
        "HTTP_PROXY": "http://http-proxy:8080",
        "HTTPS_PROXY": "http://https-proxy:8443",
    }
    assert resolve_proxy(environ=env, url="http://example.test") == "http://http-proxy:8080"
    assert resolve_proxy(environ=env, url="https://example.test") == "http://https-proxy:8443"
    assert resolve_proxy(environ=env) == "http://https-proxy:8443"

    env["PATENT_SEARCH_PROXY"] = "http://patent-proxy:9000"
    assert resolve_proxy(environ=env, url="https://example.test") == "http://patent-proxy:9000"
    assert resolve_proxies(environ=env) == {
        "http": "http://patent-proxy:9000",
        "https": "http://patent-proxy:9000",
    }


def test_explicit_transport_config_overrides_environment():
    env = {"PATENT_SEARCH_PROXY": "http://env-proxy:8000", "HTTPS_PROXY": "http://https-env:8443"}
    transport = HttpTransport(
        config={"proxy": "http://config-proxy:7000", "timeout": 4.5, "backend": "urllib"},
        environ=env,
    )
    assert transport.proxies == {
        "http": "http://config-proxy:7000",
        "https": "http://config-proxy:7000",
    }
    assert transport.timeout == 4.5
    assert transport.backend == "urllib"


def test_scheme_specific_mapping_config_overrides_only_its_scheme():
    env = {"HTTP_PROXY": "http://http-env:8080", "HTTPS_PROXY": "http://https-env:8443"}
    transport = HttpTransport(
        config={"proxies": {"https": "http://https-config:9443"}},
        environ=env,
        backend="urllib",
    )
    assert transport.proxies == {
        "https": "http://https-config:9443",
        "http": "http://http-env:8080",
    }
    assert transport.backend == "urllib"


def test_httpx_backend_is_selected_when_installed():
    import pytest
    pytest.importorskip("httpx")
    transport = HttpTransport(proxy="http://127.0.0.1:7890", environ={}, backend="auto")
    assert transport.backend == "httpx"
    assert transport.proxies["https"] == "http://127.0.0.1:7890"
    transport.close()


def test_patent_search_timeout_environment_setting_is_used():
    transport = HttpTransport(environ={"PATENT_SEARCH_HTTP_TIMEOUT": "19.5"}, backend="urllib")
    assert transport.timeout == 19.5


def test_httpresponse_contract_remains_compatible():
    response = HttpResponse(200, "<html/>", {"content-type": "text/html"}, "https://example.test")
    assert response.status == 200
    assert response.body == "<html/>"


def test_custom_transport_timeouts_are_normalized():
    import pytest

    class TimeoutClient:
        def request(self, *args, **kwargs):
            raise TimeoutError("timed out")

    transport = HttpTransport(client=TimeoutClient(), environ={})
    with pytest.raises(RuntimeError, match="request timeout"):
        transport.get("https://example.test")
