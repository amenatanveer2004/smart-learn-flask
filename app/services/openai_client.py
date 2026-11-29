import json
import os
import urllib.request
import urllib.error


class OpenAIClient:
    def __init__(self, api_key=None, base_url=None, timeout_s=25):
        self.provider = "openai"

        openrouter_key = os.environ.get("OPENROUTER_API_KEY")
        if api_key:
            self.api_key = api_key
        elif openrouter_key:
            self.provider = "openrouter"
            self.api_key = openrouter_key
        else:
            self.api_key = os.environ.get("OPENAI_API_KEY")

        if base_url:
            self.base_url = base_url.rstrip("/")
        elif self.provider == "openrouter":
            self.base_url = (os.environ.get("OPENROUTER_BASE_URL") or "https://openrouter.ai/api/v1").rstrip("/")
        else:
            self.base_url = (os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.timeout_s = int(timeout_s)

        # Many environments set a global HTTP(S)_PROXY. If that proxy is misconfigured,
        # requests to OpenRouter/OpenAI can fail with connection refused.
        # Default: bypass proxies for OpenRouter unless explicitly enabled.
        self.use_proxy = True
        if self.provider == "openrouter" and (os.environ.get("OPENROUTER_USE_PROXY") or "0") != "1":
            self.use_proxy = False

    def is_configured(self):
        return bool(self.api_key)

    def _request(self, path, payload):
        if not self.api_key:
            raise RuntimeError("API key is not configured")
        url = self.base_url + path
        body = json.dumps(payload).encode("utf-8")

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if self.provider == "openrouter":
            referer = os.environ.get("OPENROUTER_HTTP_REFERER") or os.environ.get("OPENROUTER_REFERER")
            title = os.environ.get("OPENROUTER_APP_TITLE") or os.environ.get("OPENROUTER_TITLE")
            if referer:
                headers["HTTP-Referer"] = referer
            if title:
                headers["X-Title"] = title
                # Some OpenRouter examples/docs also use this header name.
                headers["X-OpenRouter-Title"] = title

        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers=headers,
        )
        try:
            opener = None
            if not self.use_proxy:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            if opener:
                resp_ctx = opener.open(req, timeout=self.timeout_s)
            else:
                resp_ctx = urllib.request.urlopen(req, timeout=self.timeout_s)
            with resp_ctx as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw)
        except urllib.error.HTTPError as e:
            raw = ""
            try:
                raw = e.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            name = "OpenRouter" if self.provider == "openrouter" else "OpenAI"
            raise RuntimeError(f"{name} HTTP {e.code}: {raw or e.reason}")
        except urllib.error.URLError as e:
            name = "OpenRouter" if self.provider == "openrouter" else "OpenAI"
            raise RuntimeError(f"{name} connection error: {e}")

    def chat(self, messages, model=None, temperature=0.2, max_tokens=700):
        if self.provider == "openrouter":
            model = model or os.environ.get("OPENROUTER_CHAT_MODEL") or os.environ.get("OPENAI_CHAT_MODEL") or "openai/gpt-oss-120b:free"
        else:
            model = model or os.environ.get("OPENAI_CHAT_MODEL") or "gpt-4o-mini"
        payload = {
            "model": model,
            "messages": messages,
            "temperature": float(temperature),
            "max_tokens": int(max_tokens),
        }
        data = self._request("/chat/completions", payload)
        try:
            return data["choices"][0]["message"]["content"]
        except Exception:
            raise RuntimeError("Unexpected OpenAI response format")

    def embed(self, texts, model=None):
        if self.provider == "openrouter":
            model = model or os.environ.get("OPENROUTER_EMBED_MODEL") or os.environ.get("OPENAI_EMBED_MODEL") or "text-embedding-3-small"
        else:
            model = model or os.environ.get("OPENAI_EMBED_MODEL") or "text-embedding-3-small"
        payload = {"model": model, "input": texts}
        data = self._request("/embeddings", payload)
        try:
            return [row["embedding"] for row in data["data"]]
        except Exception:
            raise RuntimeError("Unexpected OpenAI embeddings response format")
