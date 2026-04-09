from pathlib import Path

import image_to_chart.openai_extractor as extractor_module


class DummyResponses:
    def __init__(self) -> None:
        self.parse = object()


class DummyClient:
    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs
        self.responses = DummyResponses()


def test_openai_backend_uses_standard_openai_key(monkeypatch) -> None:
    monkeypatch.delenv("AZURE_OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("AZURE_OPENAI_ENDPOINT", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(extractor_module, "OpenAI", DummyClient)

    backend = extractor_module.OpenAIVisionBackend(provider="openai", model=None)

    assert isinstance(backend.client, DummyClient)
    assert backend.client.kwargs["api_key"] == "sk-test"
    assert backend.model == "gpt-4.1"


def test_openai_backend_uses_azure_certificate_flow(monkeypatch, tmp_path: Path) -> None:
    certificate_path = tmp_path / "client.pem"
    certificate_path.write_text("fake-certificate")

    captured: dict[str, object] = {}

    class DummyCredential:
        def __init__(self, tenant_id: str, client_id: str, certificate_path: str, **kwargs) -> None:
            captured["credential"] = {
                "tenant_id": tenant_id,
                "client_id": client_id,
                "certificate_path": certificate_path,
                "kwargs": kwargs,
            }

    def fake_token_provider(credential, scope: str):
        captured["token_provider"] = {"credential": credential, "scope": scope}
        return "token-provider"

    monkeypatch.setenv("AZURE_OPENAI_BASE_URL", "https://example-resource.openai.azure.com")
    monkeypatch.setenv("AZURE_TENANT_ID", "tenant-123")
    monkeypatch.setenv("AZURE_CLIENT_ID", "client-456")
    monkeypatch.setenv("AZURE_CLIENT_CERTIFICATE_PATH", str(certificate_path))
    monkeypatch.setenv("AZURE_CLIENT_CERTIFICATE_PASSWORD", "secret")
    monkeypatch.setenv("AZURE_CLIENT_SEND_CERTIFICATE_CHAIN", "true")
    monkeypatch.setenv("AZURE_OPENAI_DEPLOYMENT", "chart-deployment")

    monkeypatch.setattr(extractor_module, "CertificateCredential", DummyCredential)
    monkeypatch.setattr(extractor_module, "get_bearer_token_provider", fake_token_provider)
    monkeypatch.setattr(extractor_module, "OpenAI", DummyClient)

    backend = extractor_module.OpenAIVisionBackend(provider="azure", model=None)

    assert isinstance(backend.client, DummyClient)
    assert backend.client.kwargs["api_key"] == "token-provider"
    assert backend.client.kwargs["base_url"] == "https://example-resource.openai.azure.com/openai/v1/"
    assert backend.model == "chart-deployment"
    assert captured["credential"] == {
        "tenant_id": "tenant-123",
        "client_id": "client-456",
        "certificate_path": str(certificate_path),
        "kwargs": {"password": "secret", "send_certificate_chain": True},
    }
    assert captured["token_provider"]["scope"] == extractor_module.AZURE_OPENAI_DEFAULT_SCOPE
