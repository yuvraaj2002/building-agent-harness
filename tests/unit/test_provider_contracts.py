import httpx

from harness.providers import ContextPreflight, Model, OllamaModel, OpenRouterModel, PromptEstimator, StructuredModel


def test_provider_capabilities_are_separate_from_base_model_contract():
    ollama = OllamaModel(client=httpx.Client())
    cloud = OpenRouterModel(model="example/model", api_key="test-key", client=httpx.Client())
    try:
        assert isinstance(ollama, Model)
        assert isinstance(ollama, ContextPreflight)
        assert isinstance(ollama, StructuredModel) is False

        assert isinstance(cloud, Model)
        assert isinstance(cloud, ContextPreflight)
        assert isinstance(cloud, PromptEstimator)
        assert isinstance(cloud, StructuredModel)
    finally:
        ollama.close()
        cloud.close()


def test_model_contract_does_not_require_optional_capabilities():
    class MinimalModel:
        def generate(self, messages, *, on_token=None, model=None):
            raise NotImplementedError

    model = MinimalModel()
    assert isinstance(model, Model)
    assert not isinstance(model, ContextPreflight)
    assert not isinstance(model, PromptEstimator)
    assert not isinstance(model, StructuredModel)
