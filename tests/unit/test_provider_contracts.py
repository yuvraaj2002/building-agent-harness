import httpx

from harness.providers import ModelAdapter, ModelCapabilities, ModelMetadata, OpenRouterAdapter


def test_provider_adapter_exposes_one_complete_contract():
    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(
            200, json={"data": [{"id": "example/model", "context_length": 128_000}]},
        ),
    ))
    cloud = OpenRouterAdapter(model="example/model", api_key="test-key", client=client)
    try:
        assert isinstance(cloud, ModelAdapter)
        assert cloud.capabilities.prompt_estimation
        assert isinstance(cloud.capabilities, ModelCapabilities)
        assert isinstance(cloud.metadata, ModelMetadata)
    finally:
        cloud.close()


def test_adapter_contract_requires_metadata_and_generation():
    class MinimalModel:
        def generate(self, messages, *, on_token=None, model=None):
            raise NotImplementedError

    assert not isinstance(MinimalModel(), ModelAdapter)


def test_adapter_contract_does_not_require_provider_preflight_endpoints():
    class LocalBudgetModel:
        metadata = ModelMetadata()

        def generate(self, messages, *, on_token=None, model=None):
            raise NotImplementedError

    assert isinstance(LocalBudgetModel(), ModelAdapter)
