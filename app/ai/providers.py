"""Optional AI provider adapters.

Providers return the OpenAI-compatible response shape consumed by LLMPlanner.
Ollama is local-only by default; it never needs an API key.
"""
from __future__ import annotations

import json
import urllib.error
from urllib.parse import urlsplit
import urllib.request
from typing import Callable, Optional


class ProviderUnavailable(Exception):
    """The configured provider cannot answer safely right now."""


OLLAMA_DEFAULT_MODEL = "llama3"
OLLAMA_DEFAULT_PORT = 11434


class _RejectRedirects(urllib.request.HTTPRedirectHandler):
    """Never follow an Ollama redirect; the redirected host is untrusted."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ProviderUnavailable("تم رفض تحويل رابط Ollama لأسباب أمنية")


def validate_ollama_url(url: str) -> str:
    """Validate and normalize an Ollama endpoint without permitting data exfiltration.

    Ollama is intentionally limited to plain HTTP on the local machine.  This
    prevents a malformed URL such as ``localhost@external.example`` from
    sending conversation content to a remote host.
    """
    if not isinstance(url, str) or not url.strip() or len(url) > 2048:
        raise ValueError("رابط Ollama غير صالح")
    value = url.strip()
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise ValueError("رابط Ollama غير صالح") from exc
    if parsed.scheme.lower() != "http" or not parsed.netloc:
        raise ValueError("رابط Ollama غير صالح")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("رابط Ollama لا يقبل بيانات دخول")
    if hostname is None or hostname.lower() not in {"localhost", "127.0.0.1"}:
        raise ValueError("رابط Ollama يجب أن يشير إلى الجهاز المحلي")
    if port != OLLAMA_DEFAULT_PORT:
        raise ValueError("منفذ Ollama غير صالح؛ المنفذ المسموح هو 11434")
    if parsed.query or parsed.fragment:
        raise ValueError("رابط Ollama لا يقبل query أو fragment")
    if not parsed.path or not parsed.path.startswith("/"):
        raise ValueError("مسار Ollama غير صالح")
    return value.rstrip("/")


class OllamaProvider:
    name = "ollama"

    def __init__(self, url: str = "http://127.0.0.1:11434/api/chat", model: str = "llama3",
                 urlopen: Optional[Callable] = None):
        self.url = validate_ollama_url(url)
        self.model = model.strip() if isinstance(model, str) and model.strip() else OLLAMA_DEFAULT_MODEL
        self._urlopen = urlopen
        self._opener = urllib.request.build_opener(_RejectRedirects())

    def available(self) -> bool:
        # Do not probe localhost during startup or settings display.
        return bool(self.url)

    def complete(self, payload: dict, should_stop: Optional[Callable[[], bool]] = None) -> dict:
        if should_stop is not None and should_stop():
            raise ProviderUnavailable("تم إلغاء طلب Ollama")
        body = {
            "model": payload.get("model") or self.model,
            "messages": payload.get("messages", []),
            "stream": False,
            "options": {"temperature": payload.get("temperature", 0)},
        }
        request = urllib.request.Request(
            self.url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            opener = self._urlopen or self._opener.open
            with opener(request, timeout=30) as response:
                raw = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                detail = json.loads(exc.read().decode("utf-8"))
            except (OSError, UnicodeDecodeError, ValueError):
                detail = {}
            message = detail.get("error", "") if isinstance(detail, dict) else ""
            if "model" in str(message).lower() and "not found" in str(message).lower():
                raise ProviderUnavailable(f"نموذج Ollama غير موجود: {self.model}") from exc
            raise ProviderUnavailable("تعذر الاتصال بمزود Ollama المحلي") from exc
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError) as exc:
            raise ProviderUnavailable("تعذر الاتصال بمزود Ollama المحلي") from exc
        if should_stop is not None and should_stop():
            raise ProviderUnavailable("تم إلغاء طلب Ollama")
        if isinstance(raw, dict) and raw.get("error"):
            message = str(raw["error"])
            if "model" in message.lower() and "not found" in message.lower():
                raise ProviderUnavailable(f"نموذج Ollama غير موجود: {self.model}")
            raise ProviderUnavailable("تعذر تنفيذ طلب Ollama المحلي")
        try:
            content = raw["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise ProviderUnavailable("رد غير متوقع من Ollama") from exc
        return {"choices": [{"message": {"content": content}}]}
