import httpx

from harness.providers import ModelAdapter, ModelCapabilities, OpenRouterAdapter


def test_provider_adapter_exposes_one_complete_contract():
    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(
            200, json={"data": [{"id": "example/model", "context_length": 128_000}]},
        ),
    ))
    cloud = OpenRouterAdapter(model="example/model", api_key="test-key", client=client)
    try:
        assert isinstance(cloud, ModelAdapter)
        assert cloud.capabilities.structured_output
        assert cloud.capabilities.prompt_estimation
        assert isinstance(cloud.capabilities, ModelCapabilities)
    finally:
        cloud.close()


def test_adapter_contract_requires_all_provider_operations():
    class MinimalModel:
        def generate(self, messages, *, on_token=None, model=None):
            raise NotImplementedError

    assert not isinstance(MinimalModel(), ModelAdapter)
