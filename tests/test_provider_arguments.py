import os
import sys
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import chatbot


class FakeMessage:
    content = "A generated title"

class FakeChoice:
    message = FakeMessage()
    finish_reason = "stop"

class FakeResponse:
    choices = [FakeChoice()]
    usage = None

class FakeCompletions:
    def __init__(self, captured):
        self.captured = captured
    def create(self, **kwargs):
        self.captured.append(kwargs)
        return FakeResponse()

class FakeClient:
    def __init__(self, captured):
        self.chat = types.SimpleNamespace(
            completions=FakeCompletions(captured)
        )

class ProviderArgumentTests(unittest.TestCase):
    def run_provider(self, name, model):
        captured = []
        chatbot.PROVIDERS[name]["model"] = model
        with patch.object(chatbot, "_configured_providers", return_value=[name]), \
             patch.object(chatbot, "_provider_client", return_value=FakeClient(captured)):
            result, metadata = chatbot._provider_completion_with_metadata(
                [{"role": "user", "content": "test"}], max_tokens=60
            )
        self.assertEqual(result, "A generated title")
        self.assertEqual(metadata["provider"], name)
        return captured[0]

    def test_groq_extensions_are_in_extra_body(self):
        kwargs = self.run_provider("groq", "openai/gpt-oss-120b")
        self.assertNotIn("include_reasoning", kwargs)
        self.assertNotIn("reasoning_effort", kwargs)
        self.assertEqual(kwargs["extra_body"]["include_reasoning"], False)
        self.assertEqual(kwargs["extra_body"]["reasoning_effort"], "low")

    def test_openrouter_provider_is_in_extra_body(self):
        kwargs = self.run_provider("openrouter", "openrouter/free")
        self.assertNotIn("provider", kwargs)
        self.assertEqual(kwargs["extra_body"]["provider"]["allow_fallbacks"], True)

if __name__ == "__main__":
    unittest.main()
