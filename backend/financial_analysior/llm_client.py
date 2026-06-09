"""
LLM Client abstraction supporting both Claude (Anthropic) and OpenAI APIs.
"""
import os
import json
from typing import Optional


class LLMClient:
    def __init__(self, provider: str = None, api_key: str = None, model: str = None):
        self.provider = provider or os.environ.get("LLM_PROVIDER", "openai")
        self.api_key = api_key
        self.model = model
        self._client = None

    def _get_client(self):
        if self._client:
            return self._client
        if self.provider == "anthropic":
            from anthropic import Anthropic
            key = self.api_key or os.environ.get("ANTHROPIC_API_KEY", "")
            self._client = Anthropic(api_key=key)
        else:
            from openai import OpenAI
            key = self.api_key or os.environ.get("OPENAI_API_KEY", "")
            self._client = OpenAI(api_key=key)
        return self._client

    def _default_model(self):
        if self.model:
            return self.model
        if self.provider == "anthropic":
            return "claude-sonnet-4-6"
        return "gpt-4o"

    def complete(self, system_prompt: str, user_prompt: str, json_mode: bool = False,
                 max_tokens: int = 4000) -> str:
        client = self._get_client()
        model = self._default_model()

        if self.provider == "anthropic":
            kwargs = {
                "model": model,
                "max_tokens": max_tokens,
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_prompt}]
            }
            resp = client.messages.create(**kwargs)
            return resp.content[0].text
        else:
            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ]
            kwargs = {
                "model": model,
                "max_tokens": max_tokens,
                "messages": messages
            }
            if json_mode:
                kwargs["response_format"] = {"type": "json_object"}
            resp = client.chat.completions.create(**kwargs)
            return resp.choices[0].message.content

    def complete_json(self, system_prompt: str, user_prompt: str, max_tokens: int = 4000) -> dict:
        import re
        text = self.complete(system_prompt, user_prompt, json_mode=True, max_tokens=max_tokens)
        # Strip markdown code fences if present
        text = re.sub(r"^```(?:json)?\s*", "", text.strip())
        text = re.sub(r"\s*```$", "", text)
        return json.loads(text)


# Global instance - can be reconfigured at runtime
_global_client: Optional[LLMClient] = None


def get_llm_client() -> LLMClient:
    global _global_client
    if _global_client is None:
        _global_client = LLMClient()
    return _global_client


def configure_llm(provider: str, api_key: str, model: str = None):
    global _global_client
    _global_client = LLMClient(provider=provider, api_key=api_key, model=model)
