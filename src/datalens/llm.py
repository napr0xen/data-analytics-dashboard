"""Model providers behind one small interface: chat(system, turns, tools) -> (text, calls)."""

import json
import os

import httpx

ANTHROPIC_MODEL = "claude-sonnet-5-6"
OLLAMA_MODEL = "qwen3:4b"


class ProviderError(RuntimeError):
    pass


class Anthropic:
    name = "anthropic"

    def __init__(self, model: str | None = None, client=None):
        import anthropic

        self.model = model or ANTHROPIC_MODEL
        self.client = client or anthropic.Anthropic(timeout=90, max_retries=2)
        self.messages: list = []

    def start(self, history: list[dict], question: str) -> None:
        self.messages = [{"role": m["role"], "content": m["content"]} for m in history]
        self.messages.append({"role": "user", "content": question})

    def step(self, system: str, tools: list[dict]) -> tuple[str, list[dict]]:
        import anthropic

        try:
            reply = self.client.messages.create(
                model=self.model, max_tokens=8000, system=system, messages=self.messages,
                tools=[{"name": t["name"], "description": t["description"], "input_schema": t["schema"]}
                       for t in tools])
        except anthropic.AnthropicError as exc:
            raise ProviderError(f"Claude API call failed: {type(exc).__name__}: {str(exc)[:200]}") from exc
        if reply.stop_reason == "refusal":
            raise ProviderError("The model declined to answer this question")
        # Content goes back unchanged: thinking blocks must accompany their tool calls.
        self.messages.append({"role": "assistant", "content": reply.content})
        text = "".join(b.text for b in reply.content if b.type == "text")
        if reply.stop_reason != "tool_use":
            return text, []
        return text, [{"id": b.id, "name": b.name, "input": b.input}
                      for b in reply.content if b.type == "tool_use"]

    def give(self, outputs: list[dict]) -> None:
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": o["id"], "content": o["content"], "is_error": o["is_error"]}
            for o in outputs]})


class Ollama:
    name = "ollama"

    def __init__(self, model: str | None = None, host: str | None = None, client=None):
        self.model = model or OLLAMA_MODEL
        host = host or os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434"
        self.host = host if "://" in host else f"http://{host}"
        self.client = client or httpx.Client(timeout=300)
        self.messages: list = []

    def start(self, history: list[dict], question: str) -> None:
        self.messages = [{"role": m["role"], "content": m["content"]} for m in history]
        self.messages.append({"role": "user", "content": question})

    def step(self, system: str, tools: list[dict]) -> tuple[str, list[dict]]:
        body = {
            "model": self.model, "stream": False, "think": False,
            "options": {"temperature": 0, "num_ctx": 16384},
            "messages": [{"role": "system", "content": system}, *self.messages],
            "tools": [{"type": "function", "function": {
                "name": t["name"], "description": t["description"], "parameters": t["schema"]}} for t in tools],
        }
        try:
            response = self.client.post(f"{self.host}/api/chat", json=body)
            response.raise_for_status()
            message = response.json()["message"]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            # The exception text can contain the host URL, including any credentials in it.
            status = getattr(getattr(exc, "response", None), "status_code", None)
            detail = f"HTTP {status}" if status else type(exc).__name__
            raise ProviderError(f"Ollama call failed ({detail})") from exc
        self.messages.append(message)
        calls = []
        for i, call in enumerate(message.get("tool_calls") or []):
            args = call["function"].get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            calls.append({"id": str(i), "name": call["function"]["name"], "input": args})
        # Some local models print their reasoning even with think=False.
        return message.get("content", "").split("</think>")[-1], calls

    def give(self, outputs: list[dict]) -> None:
        self.messages += [{"role": "tool", "tool_name": o["name"], "content": o["content"]} for o in outputs]


def installed_ollama_models() -> list[str]:
    host = os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434"
    host = host if "://" in host else f"http://{host}"
    try:
        return [m["name"] for m in httpx.get(f"{host}/api/tags", timeout=1).json()["models"]]
    except (httpx.HTTPError, KeyError, ValueError):
        return []


def make_provider():
    """Returns a provider, or None for the offline planner."""
    choice = os.environ.get("DATALENS_PROVIDER", "").strip().lower()
    model = os.environ.get("DATALENS_MODEL", "").strip() or None
    if not choice:
        if os.environ.get("ANTHROPIC_API_KEY"):
            choice = "anthropic"
        elif (model or OLLAMA_MODEL) in installed_ollama_models():
            choice = "ollama"
        else:
            choice = "offline"
    if choice == "anthropic":
        return Anthropic(model)
    if choice == "ollama":
        return Ollama(model)
    if choice != "offline":
        raise ProviderError(f"Unknown DATALENS_PROVIDER: {choice}")
    return None
