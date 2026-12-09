import json

import pytest

from src.tsp.etl import ptv


@pytest.fixture
def key_file(tmp_path, monkeypatch):
    path = tmp_path / ".env.ptv"
    monkeypatch.setattr(ptv, "LOCAL_KEY_FILE", path)
    monkeypatch.delenv("PTV_API_KEY", raising=False)
    return path


@pytest.mark.parametrize("value", ["LOCAL_TEST_KEY", '"LOCAL_TEST_KEY"', "'LOCAL_TEST_KEY'"])
def test_file_key_used_only_in_header_and_redacted_from_response(key_file, value):
    key_file.write_text(f"# Clave de prueba\nPTV_API_KEY={value}\n", encoding="utf-8-sig")
    requests = []
    class Response:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self): return b'{"echo":"LOCAL_TEST_KEY"}'
    def opener(request, **kwargs):
        requests.append(request)
        return Response()
    client = ptv.PtvClient(max_http_requests=1, opener=opener)
    result = client.get_route_between([-8.4, 43.3], [-8.6, 42.9], "2026-12-09T10:00:00+01:00", execute=True)
    assert requests[0].get_header("Apikey") == "LOCAL_TEST_KEY"
    assert result["echo"] == "[REDACTED]"
    assert "LOCAL_TEST_KEY" not in requests[0].full_url
    assert "LOCAL_TEST_KEY" not in json.dumps(client.log)


def test_explicit_key_and_environment_take_precedence_without_reading_file(key_file, monkeypatch):
    key_file.write_text("invalid file that must not be read", encoding="utf-8")
    monkeypatch.setenv("PTV_API_KEY", "ENV_TEST_KEY")
    env_client = ptv.PtvClient(); env_client.require_key()
    assert env_client._api_key == "ENV_TEST_KEY"
    explicit = ptv.PtvClient(api_key="PROMPT_TEST_KEY"); explicit.require_key()
    assert explicit._api_key == "PROMPT_TEST_KEY"


@pytest.mark.parametrize("content", [None, "# Pegar clave\nPTV_API_KEY=\n", "PTV_API_KEY=''\n"])
def test_missing_or_empty_key_never_calls_http(key_file, content):
    if content is not None: key_file.write_text(content, encoding="utf-8")
    client = ptv.PtvClient(opener=lambda *a, **k: pytest.fail("sin HTTP"))
    with pytest.raises(ptv.PtvError, match="complete .env.ptv"):
        client.get_route_between([-8.4, 43.3], [-8.6, 42.9], "2026-12-09T10:00:00+01:00", execute=True)
    assert client.http_requests_made == 0


@pytest.mark.parametrize("content", ["PTV_API_KEY=SECRET_ONE\nPTV_API_KEY=SECRET_TWO", 'PTV_API_KEY="SECRET_ONE', "SECRET_ONE"])
def test_invalid_file_error_never_discloses_key(key_file, content):
    key_file.write_text(content, encoding="utf-8")
    client = ptv.PtvClient()
    with pytest.raises(ptv.PtvError) as exc: client.require_key()
    assert "SECRET_ONE" not in str(exc.value) and "SECRET_TWO" not in str(exc.value)


def test_offline_plan_does_not_read_local_secret(key_file):
    key_file.write_text("invalid file", encoding="utf-8")
    client = ptv.PtvClient(opener=lambda *a, **k: pytest.fail("sin HTTP"))
    plan = client.get_route_between([-8.4, 43.3], [-8.6, 42.9], "2026-12-09T10:00:00+01:00")
    assert plan["method"] == "GET" and client.http_requests_made == 0
