import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import chatbot


class ProviderCompletionTests(unittest.TestCase):
    def test_groq_gpt_oss_suppresses_reasoning_and_extracts_text(self):
        message = SimpleNamespace(content=[SimpleNamespace(text="Pearl AI Title")])
        choice = SimpleNamespace(message=message, finish_reason="stop")
        response = SimpleNamespace(choices=[choice], usage=None)
        fake_client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=lambda **kwargs: self._capture(kwargs, response))
            )
        )
        with patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "OPENROUTER_API_KEY": "", "GEMINI_API_KEY": ""}, clear=False), \
             patch.object(chatbot, "_provider_client", return_value=fake_client):
            text, metadata = chatbot._provider_completion_with_metadata(
                [{"role": "user", "content": "Create a title"}], max_tokens=60
            )
        self.assertEqual(text, "Pearl AI Title")
        self.assertEqual(metadata["provider"], "groq")
        self.assertEqual(self.request_options["reasoning_effort"], "low")
        self.assertIs(self.request_options["include_reasoning"], False)
        self.assertEqual(self.request_options["max_completion_tokens"], 256)

    def _capture(self, kwargs, response):
        self.request_options = kwargs
        return response

    def test_gemini_legacy_model_names_are_migrated(self):
        with patch.dict(os.environ, {"GEMINI_MODEL": "gemini-2.5-flash"}, clear=False):
            self.assertEqual(chatbot._gemini_model_from_env("GEMINI_MODEL"), "gemini-3.8-flash")
        with patch.dict(os.environ, {"GEMINI_MODEL": "gemini-3.5-flash"}, clear=False):
            self.assertEqual(chatbot._gemini_model_from_env("GEMINI_MODEL"), "gemini-3.8-flash")

    def test_empty_provider_response_is_not_silently_accepted(self):
        choice = SimpleNamespace(message=SimpleNamespace(content=""), finish_reason="length")
        response = SimpleNamespace(choices=[choice], usage=None)
        fake_client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=lambda **kwargs: response)
            )
        )
        with patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "OPENROUTER_API_KEY": "", "GEMINI_API_KEY": ""}, clear=False), \
             patch.object(chatbot, "_provider_client", return_value=fake_client):
            with self.assertRaisesRegex(RuntimeError, "empty final text"):
                chatbot._provider_completion_with_metadata(
                    [{"role": "user", "content": "Create a title"}], max_tokens=60
                )


if __name__ == "__main__":
    unittest.main()
