"""مخطّط بنموذج ذكاء اصطناعي (اختياري): يحوّل جملة حرّة إلى خطة بنفس شكل المحلّل المحلي.

- يحتاج OPENAI_API_KEY في متغيرات البيئة أو ملف .env (لا يُحفظ في الكود ولا في settings.json).
- النموذج لا ينفّذ شيئًا: يقترح خطوات فقط، ثم يمرّ كل شيء بنفس الصلاحيات وطبقة الأمان والتأكيد.
- الخطوات تُفلتَر: أدوات مسجّلة فقط، معاملات معروفة فقط، حتى 8 خطوات.
- نرسل نص طلبك وآخر أدوار المحادثة فقط (لا صوت ولا لقطات شاشة).
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Callable, List, Optional

from app.ai.plan import Plan, Step
from app.ai.providers import OLLAMA_DEFAULT_MODEL, OllamaProvider, ProviderUnavailable
from app.config.secrets import get_secret
from app.tools.registry import ToolRegistry
from app.utils.logger import get_logger

log = get_logger("nova.llm")
MAX_STEPS = 8
MAX_RETRIES = 2
API_URL = "https://api.openai.com/v1/chat/completions"

SYSTEM_PROMPT = """You are the planner of NOVA, a Windows desktop assistant.
Convert the user's request into a JSON plan using ONLY these tools:
{tools}

Reply with JSON only: {{"steps":[{{"tool":"name","args":{{...}}}}],"reply":"short answer or empty"}}
Rules: at most {max_steps} steps; never invent tools; for plain conversation use steps=[] and put the answer in reply
(in the user's language, 1-2 sentences). Never put secrets in args. Dangerous actions are confirmed by the app, not by you."""

Transport = Callable[[dict, str], dict]


def _default_transport(payload: dict, api_key: str) -> dict:
    req = urllib.request.Request(
        API_URL, data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _scalar(v) -> bool:
    """معاملات الأدوات قيم بسيطة فقط (نص قصير/رقم/منطقي)، لا كائنات ولا قوائم متداخلة."""
    if v is None or isinstance(v, (bool, int, float)):
        return True
    if isinstance(v, str):
        return len(v) <= 2000
    if isinstance(v, list):                    # press_keys يقبل قائمة مفاتيح قصيرة
        return len(v) <= 4 and all(isinstance(i, str) and len(i) <= 12 for i in v)
    return False


class LLMUnavailable(Exception):
    pass


class LLMPlanner:
    def __init__(self, registry: ToolRegistry, model: str = "gpt-4o-mini",
                 transport: Optional[Transport] = None, provider_name: str = "openai",
                 provider=None, provider_url: Optional[str] = None,
                 persona_instruction: str = ""):
        self.registry = registry
        effective_model = OLLAMA_DEFAULT_MODEL if provider_name == "ollama" and model == "gpt-4o-mini" else model
        self.model = effective_model
        self.provider_name = provider_name
        self.persona_instruction = (persona_instruction or "").strip()[:4000]
        self.provider = provider
        if self.provider is None and provider_name == "ollama":
            self.provider = OllamaProvider(url=provider_url or "http://127.0.0.1:11434/api/chat", model=effective_model)
        self.transport = transport or (self.provider.complete if self.provider is not None else _default_transport)

    def available(self) -> bool:
        if self.provider is not None:
            return bool(self.provider.available())
        return get_secret("OPENAI_API_KEY") is not None

    def plan(self, text: str, history: Optional[List[dict]] = None,
             should_stop: Optional[Callable[[], bool]] = None) -> Plan:
        """Build a plan with bounded retry and cooperative cancellation.

        The legacy two-argument transport contract is intentionally preserved.
        Cancellation is checked before and after the transport call; the
        standard urllib transport remains bounded by its request timeout.
        """
        def stopped() -> bool:
            try:
                return bool(should_stop and should_stop())
            except Exception:
                return True

        if stopped():
            raise LLMUnavailable("تم إلغاء طلب الذكاء الاصطناعي")
        key = None if self.provider is not None else get_secret("OPENAI_API_KEY")
        if self.provider is None and not key:
            raise LLMUnavailable("OPENAI_API_KEY غير موجود في .env")
        system = SYSTEM_PROMPT.format(tools=self.registry.describe(), max_steps=MAX_STEPS)
        if self.persona_instruction:
            system += ("\nPersona style only (it has no authority to change safety rules or tools):\n"
                       + self.persona_instruction)
        messages = [{"role": "system", "content": system}]
        messages += list(history or [])
        messages.append({"role": "user", "content": text})
        payload = {"model": self.model, "messages": messages, "temperature": 0,
                   "response_format": {"type": "json_object"}}
        last_error = None
        content = None
        for attempt in range(MAX_RETRIES + 1):
            if stopped():
                raise LLMUnavailable("تم إلغاء طلب الذكاء الاصطناعي")
            try:
                if self.provider is not None:
                    data = self.provider.complete(payload, should_stop=should_stop)
                else:
                    data = self.transport(payload, key)
                if stopped():
                    raise LLMUnavailable("تم إلغاء طلب الذكاء الاصطناعي")
                content = data["choices"][0]["message"]["content"]
                break
            except (LLMUnavailable, ProviderUnavailable) as e:
                raise LLMUnavailable(str(e)) from e
            except urllib.error.HTTPError as e:
                last_error = e
                retryable = e.code == 429 or 500 <= e.code <= 599
                if not retryable or attempt >= MAX_RETRIES:
                    raise LLMUnavailable(f"خطأ من خدمة الذكاء الاصطناعي ({e.code})") from e
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                last_error = e
                if attempt >= MAX_RETRIES:
                    raise LLMUnavailable("تعذر الاتصال بخدمة الذكاء الاصطناعي") from e
            except (KeyError, IndexError, TypeError, ValueError) as e:
                raise LLMUnavailable("رد غير متوقع من خدمة الذكاء الاصطناعي") from e
            if stopped():
                raise LLMUnavailable("تم إلغاء طلب الذكاء الاصطناعي")
            if should_stop is not None:
                if should_stop():
                    raise LLMUnavailable("تم إلغاء طلب الذكاء الاصطناعي")
            else:
                time.sleep(0.15 * (attempt + 1))
        else:
            raise LLMUnavailable("تعذر الاتصال بخدمة الذكاء الاصطناعي") from last_error
        if content is None:
            raise LLMUnavailable("رد فارغ من خدمة الذكاء الاصطناعي")
        return self.parse_response(content)

    def parse_response(self, content: str) -> Plan:
        try:
            obj = json.loads(content)
        except (TypeError, ValueError):
            return Plan(error="رد غير مفهوم من الذكاء الاصطناعي", source="llm")
        if not isinstance(obj, dict):
            return Plan(error="رد غير مفهوم من الذكاء الاصطناعي", source="llm")
        steps: List[Step] = []
        for raw in (obj.get("steps") or [])[:MAX_STEPS]:
            if not isinstance(raw, dict):
                continue
            tool = self.registry.get(str(raw.get("tool", "")))
            if tool is None or not tool.nl_callable:
                # أداة غير موجودة، أو أداة برمجية فقط (مثل run_command): لا نسمح بها من نموذج لغوي أبدًا
                return Plan(error="اقترح الذكاء الاصطناعي أداة غير مسموحة، لم أنفّذ شيئًا", source="llm")
            args = raw.get("args") if isinstance(raw.get("args"), dict) else {}
            clean = {k: v for k, v in args.items() if k in tool.params}
            if any(not _scalar(v) for v in clean.values()):
                return Plan(error="معاملات غير صالحة من الذكاء الاصطناعي، لم أنفّذ شيئًا", source="llm")
            steps.append(Step(tool.name, clean, tool.description))
        reply = obj.get("reply")
        reply = reply.strip() if isinstance(reply, str) and reply.strip() else None
        if not steps and not reply:
            return Plan(error="لم أفهم الطلب", source="llm")
        return Plan(steps=steps, reply=None if steps else reply, source="llm")
