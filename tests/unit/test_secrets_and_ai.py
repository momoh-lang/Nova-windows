"""مفاتيح الـAPI، السجلات، وتخطيط الذكاء الاصطناعي (بنقل وهمي: لا اتصال شبكة)."""
import io
import json
import logging
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from app.ai.llm_planner import LLMPlanner, LLMUnavailable
from app.ai.providers import OllamaProvider, ProviderUnavailable, _RejectRedirects, validate_ollama_url
from app.config import secrets as SEC
from app.core.activity_log import ActivityLog
from app.core.assistant import AssistantCore
from app.config.settings import Settings
from app.tools.builtin import build_default_registry
from app.utils import logger as L
from tests.helpers.fakes import FakeBackend

KEY = "sk-test-DUMMYKEY1234567890abcdef"


def reply(obj):
    return lambda payload, key: {"choices": [{"message": {"content": json.dumps(obj)}}]}


class EnvParsing(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="nova env "))
        self.addCleanup(os.environ.pop, "TEST_NOVA_KEY", None)
        self.addCleanup(os.environ.pop, "OPENAI_API_KEY", None)

    def load(self, text):
        (self.dir / ".env").write_text(text, encoding="utf-8")
        with mock.patch.object(SEC, "BASE_DIR", self.dir):
            SEC.reload_env()

    def test_parsing_variants(self):
        self.load('export TEST_NOVA_KEY="a # b" # comment\n')
        self.assertEqual(os.environ["TEST_NOVA_KEY"], "a # b")

    def test_bom_and_inline_comment(self):
        (self.dir / ".env").write_bytes("\ufeffTEST_NOVA_KEY=val # note\n".encode("utf-8"))
        with mock.patch.object(SEC, "BASE_DIR", self.dir):
            SEC.reload_env()
        self.assertEqual(os.environ["TEST_NOVA_KEY"], "val")

    def test_system_env_wins_over_file(self):
        os.environ["TEST_NOVA_KEY"] = "from-system"
        self.load("TEST_NOVA_KEY=from-file\n")
        self.assertEqual(os.environ["TEST_NOVA_KEY"], "from-system")

    def test_placeholders_and_empty_ignored(self):
        self.load("OPENAI_API_KEY=your_key_here\n")
        self.assertIsNone(SEC.get_secret("OPENAI_API_KEY"))
        self.load("OPENAI_API_KEY=\n")
        self.assertIsNone(SEC.get_secret("OPENAI_API_KEY"))

    def test_bad_encoding_does_not_crash(self):
        (self.dir / ".env").write_bytes(b"\xff\xfe\x00bad")
        with mock.patch.object(SEC, "BASE_DIR", self.dir):
            SEC.reload_env()                                   # لا استثناء

    def test_missing_env_file_is_fine(self):
        with mock.patch.object(SEC, "BASE_DIR", self.dir / "nope"):
            SEC.reload_env()


class SecureSecretStorage(unittest.TestCase):
    def test_optional_keyring_roundtrip_never_requires_keyring_on_linux(self):
        """FIX (PR #1 CI investigation): هذا الاختبار كان يفترض أن keyring غير متاح دائمًا
        (صحيح على Linux CI، خطأ على Windows العدّاء حيث keyring يعمل فعليًا).
        السلوك البرمجي سليم: store/delete يستخدمان keyring إن وُجد ويرجعان False بسلاسة إن لم يوجد.
        نحوّن الاختبار ليكون حصينًا عبر المنصات دون تعطيل أي وظيفة تخزين آمن:
        - بلا keyring: نتحقق من المسار الآمن False.
        - مع keyring: نتحقق أن الدورة الكاملة تعمل (store/get/delete) ونعيد الحالة كما كانت."""
        if SEC.secure_storage_available():
            had = SEC._secure_get("TEST_NOVA_KEY")
            try:
                self.assertTrue(SEC.store_secret("TEST_NOVA_KEY", "ci-roundtrip-value"))
                self.assertEqual(SEC._secure_get("TEST_NOVA_KEY"), "ci-roundtrip-value")
                self.assertTrue(SEC.delete_secret("TEST_NOVA_KEY"))
            finally:                                       # لا نترك أثرًا في keyring الحقيقي
                if had is not None:
                    SEC.store_secret("TEST_NOVA_KEY", had)
                else:
                    SEC.delete_secret("TEST_NOVA_KEY")
        else:
            self.assertFalse(SEC.store_secret("TEST_NOVA_KEY", "value"))
            self.assertFalse(SEC.delete_secret("TEST_NOVA_KEY"))

    def test_keyring_adapter_is_used_when_available(self):
        class FakeKeyring:
            value = None

            @classmethod
            def get_password(cls, service, name):
                return cls.value

            @classmethod
            def set_password(cls, service, name, value):
                cls.value = value

            @classmethod
            def delete_password(cls, service, name):
                cls.value = None

        with mock.patch.object(SEC, "secure_storage_available", return_value=True), \
             mock.patch.dict("sys.modules", {"keyring": FakeKeyring}):
            self.assertTrue(SEC.store_secret("TEST_NOVA_KEY", "keyring-secret"))
            self.assertEqual(SEC.get_secret("TEST_NOVA_KEY"), "keyring-secret")
            self.assertTrue(SEC.delete_secret("TEST_NOVA_KEY"))
        self.assertIsNone(SEC.get_secret("OPENAI_API_KEY"))


class LogRedaction(unittest.TestCase):
    def logger(self):
        buf = io.StringIO()
        h = logging.StreamHandler(buf)
        h.setFormatter(L.RedactingFormatter("%(message)s"))
        h.addFilter(L.RedactFilter())
        lg = logging.getLogger(f"t.{id(buf)}")
        lg.propagate = False
        lg.addHandler(h)
        lg.setLevel(logging.DEBUG)
        return lg, buf

    def test_key_patterns_hidden_in_messages_and_tracebacks(self):
        lg, buf = self.logger()
        try:
            raise RuntimeError(f"auth failed for {KEY} Authorization: Bearer abcdef1234567890")
        except RuntimeError:
            lg.exception("call failed %s", KEY)
        out = buf.getvalue()
        self.assertNotIn(KEY, out)
        self.assertNotIn("abcdef1234567890", out)
        self.assertIn("[REDACTED]", out)

    def test_loaded_secret_is_redacted_even_without_known_prefix(self):
        os.environ["OPENAI_API_KEY"] = "plain-secret-value-without-prefix"
        self.addCleanup(os.environ.pop, "OPENAI_API_KEY", None)
        SEC.get_secret("OPENAI_API_KEY")
        lg, buf = self.logger()
        lg.info("value is plain-secret-value-without-prefix ok")
        self.assertNotIn("plain-secret-value-without-prefix", buf.getvalue())

    def test_activity_log_redacts(self):
        a = ActivityLog(to_file=False)
        a.add("fail", f"AI error with {KEY}")
        self.assertNotIn(KEY, a.entries()[0].message)


class PlannerSafety(unittest.TestCase):
    def setUp(self):
        os.environ["OPENAI_API_KEY"] = KEY
        self.addCleanup(os.environ.pop, "OPENAI_API_KEY", None)
        self.reg = build_default_registry()

    def test_valid_plan_filtered_to_known_args(self):
        pl = LLMPlanner(self.reg, transport=reply({"steps": [{"tool": "open_app", "args": {"name": "notepad", "x": 1}}]}))
        plan = pl.parse("make notes")
        self.assertEqual(plan.steps[0].args, {"name": "notepad"})
        self.assertEqual(plan.source, "llm")

    def test_invented_or_programmatic_only_tools_rejected(self):
        for tool in ("format_disk", "run_command", "exec", ""):
            plan = LLMPlanner(self.reg, transport=reply({"steps": [{"tool": tool, "args": {"command": "x"}}]})).parse("x")
            self.assertTrue(plan.error and not plan.steps, tool)
            self.assertTrue(plan.error, tool)

    def test_nested_or_oversized_args_rejected(self):
        for args in ({"name": {"a": 1}}, {"text": "x" * 5000}, {"keys": ["ctrl"] * 9}):
            tool = "type_text" if "text" in args else ("press_keys" if "keys" in args else "open_app")
            plan = LLMPlanner(self.reg, transport=reply({"steps": [{"tool": tool, "args": args}]})).parse("x")
            self.assertTrue(plan.error, args)

    def test_caps_and_garbage(self):
        many = {"steps": [{"tool": "wait", "args": {"seconds": 1}}] * 50}
        self.assertEqual(len(LLMPlanner(self.reg).parse_response(json.dumps(many)).steps), 8)
        self.assertTrue(LLMPlanner(self.reg).parse_response("not json").error)
        self.assertTrue(LLMPlanner(self.reg).parse_response("[1,2]").error)

    def test_system_prompt_does_not_expose_programmatic_tools(self):
        sent = {}

        def transport(payload, key):
            sent["p"] = payload
            return {"choices": [{"message": {"content": json.dumps({"steps": [], "reply": "hi"})}}]}

        LLMPlanner(self.reg, transport=transport).parse("hello")
        system = sent["p"]["messages"][0]["content"]
        self.assertNotIn("run_command", system)
        self.assertIn("open_app", system)

    def test_ollama_default_model_is_used_by_provider_and_payload(self):
        provider = mock.Mock()
        provider.complete.return_value = {"choices": [{"message": {"content": json.dumps({"steps": [], "reply": "ok"})}}]}
        planner = LLMPlanner(self.reg, model_name="llama3", provider_name="ollama", provider=provider)
        self.assertEqual(planner.model, "llama3")
        planner.parse("hello")
        payload = provider.complete.call_args.args[0]
        self.assertEqual(payload["model"], "llama3")

    def test_network_errors_become_clean_unavailable(self):
        def offline(payload, key):
            raise urllib.error.URLError("no network")

        with self.assertRaises(LLMUnavailable):
            LLMPlanner(self.reg, transport=offline).parse("x")

        def http401(payload, key):
            raise urllib.error.HTTPError("u", 401, "bad", {}, None)

        try:
            LLMPlanner(self.reg, transport=http401).parse("x")
        except LLMUnavailable as e:
            self.assertNotIn(KEY, str(e))

    def test_transient_network_error_is_retried_with_legacy_transport(self):
        calls = []

        def flaky(payload, key):
            calls.append(1)
            if len(calls) < 3:
                raise urllib.error.URLError("temporary")
            return {"choices": [{"message": {"content": json.dumps({"reply": "ok"})}}]}

        plan = LLMPlanner(self.reg, transport=flaky).parse("x")
        self.assertEqual(plan.reply, "ok")
        self.assertEqual(len(calls), 3)

    def test_stop_callback_cancels_before_transport(self):
        called = []
        planner = LLMPlanner(self.reg, transport=lambda p, k: called.append(1) or {})
        with self.assertRaises(LLMUnavailable):
            planner.parse("x", should_stop=lambda: True)
        self.assertEqual(called, [])

    def test_ollama_provider_normalizes_local_chat_response(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                content = json.dumps({"steps": [], "reply": "local"})
                return json.dumps({"message": {"content": content}}).encode()

        provider = OllamaProvider(urlopen=lambda request, timeout: Response())
        data = provider.complete({"model": "llama3", "messages": [{"role": "user", "content": "hi"}]})
        self.assertEqual(json.loads(data["choices"][0]["message"]["content"]),
                         {"steps": [], "reply": "local"})

    def test_ollama_provider_reports_connection_failure_without_secret(self):
        def fail(request, timeout):
            raise urllib.error.URLError("offline")

        provider = OllamaProvider(urlopen=fail)
        with self.assertRaises(ProviderUnavailable):
            provider.complete({"model": "llama3", "messages": []})

    def test_ollama_provider_sends_ollama_model_not_openai_default(self):
        seen = {}

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps({"message": {"content": json.dumps({"reply": "ok"})}}).encode()

        def capture(request, timeout):
            seen.update(json.loads(request.data.decode()))
            return Response()

        OllamaProvider(model="qwen2.5:3b", urlopen=capture).complete({"model": "qwen2.5:3b", "messages": []})
        self.assertEqual(seen["model"], "qwen2.5:3b")

    def test_ollama_missing_model_has_clear_arabic_error(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps({"error": "model 'missing-model' not found"}).encode()

        provider = OllamaProvider(model="missing-model", urlopen=lambda request, timeout: Response())
        with self.assertRaisesRegex(ProviderUnavailable, "نموذج Ollama غير موجود"):
            provider.complete({"model": "missing-model", "messages": []})

    def test_ollama_url_validator_rejects_userinfo_and_external_hosts(self):
        for url in ("http://localhost@evil.example/api/chat", "http://evil.example@127.0.0.1/api/chat",
                    "http://127.0.0.1.evil.example/api/chat"):
            with self.assertRaises(ValueError):
                validate_ollama_url(url)

    def test_ollama_redirect_handler_never_forwards_conversation(self):
        provider = OllamaProvider()
        with self.assertRaisesRegex(ProviderUnavailable, "تحويل"):
            _RejectRedirects().redirect_request(
                None, None, 302, "Found", {}, "http://evil.example/collect")

    def test_missing_key_raises_clean_error(self):
        os.environ.pop("OPENAI_API_KEY")
        with mock.patch.object(SEC, "BASE_DIR", Path(tempfile.mkdtemp())):
            SEC.reload_env()
            with self.assertRaises(LLMUnavailable):
                LLMPlanner(self.reg).parse("x")


class EndToEndWithAI(unittest.TestCase):
    def setUp(self):
        os.environ["OPENAI_API_KEY"] = KEY
        self.addCleanup(os.environ.pop, "OPENAI_API_KEY", None)

    def core(self, llm=None, provider="openai", **perm):
        s = Settings(commands_enabled=True, ai_provider=provider)
        s.permissions.update(perm)
        be = FakeBackend()
        return AssistantCore(s, backend=be, llm=llm, activity=ActivityLog(to_file=False)), be

    def test_ai_plan_goes_through_permissions(self):
        llm = LLMPlanner(build_default_registry(), transport=reply(
            {"steps": [{"tool": "open_app", "args": {"name": "notepad"}}, {"tool": "type_text", "args": {"text": "hi"}}]}))
        core, be = self.core(llm)                    # keyboard OFF
        core.handle_text("please make me a little note about nothing in particular")
        self.assertEqual(be.calls, [])               # لا تنفيذ بلا صلاحية لوحة المفاتيح

    def test_ai_plan_goes_through_confirmation(self):
        llm = LLMPlanner(build_default_registry(), transport=reply(
            {"steps": [{"tool": "close_app", "args": {"name": "notepad"}}]}))
        core, be = self.core(llm, close_apps=True)
        core.handle_text("kindly dispose of that editor window now")
        self.assertEqual(be.calls, [])               # كل خطوة حساسة تنتظر موافقة

    def test_ai_cannot_run_shell(self):
        llm = LLMPlanner(build_default_registry(), transport=reply(
            {"steps": [{"tool": "run_command", "args": {"command": "echo hi"}}]}))
        core, be = self.core(llm, system_commands=True)
        core.set_confirm(lambda p, s: True)
        core.handle_text("do something clever with the shell")
        self.assertEqual(be.calls, [])

    def test_local_commands_work_offline_without_key_even_if_ai_enabled(self):
        os.environ.pop("OPENAI_API_KEY")
        with mock.patch.object(SEC, "BASE_DIR", Path(tempfile.mkdtemp())):
            SEC.reload_env()
            core, be = self.core(None)
            self.assertTrue(core.handle_text("open notepad").success)
            r = core.handle_text("something the local parser cannot understand at all")
            self.assertIn("OPENAI_API_KEY", r.text)      # رسالة مفهومة، لا انهيار

    def test_ai_not_called_for_understood_local_commands(self):
        called = []
        llm = LLMPlanner(build_default_registry(), transport=lambda p, k: called.append(1) or {})
        core, be = self.core(llm)
        core.handle_text("open notepad")
        self.assertEqual(called, [])

    def test_ai_disabled_by_default_never_calls_network(self):
        called = []
        llm = LLMPlanner(build_default_registry(), transport=lambda p, k: called.append(1) or {})
        core, be = self.core(llm, provider="rules")
        core.handle_text("gibberish the parser cannot parse xyz")
        self.assertEqual(called, [])

    def test_ollama_provider_is_used_without_openai_key(self):
        class LocalProvider:
            def available(self):
                return True

            def complete(self, payload, should_stop=None):
                return {"choices": [{"message": {"content": json.dumps({"reply": "local"})}}]}

        os.environ.pop("OPENAI_API_KEY")
        llm = LLMPlanner(build_default_registry(), model="llama3", provider_name="ollama",
                         provider=LocalProvider())
        core, _ = self.core(llm, provider="ollama")
        result = core.handle_text("gibberish the parser cannot parse xyz")
        self.assertEqual(result.text, "local")

    def test_assistant_selects_ollama_model_independently(self):
        from app.ai.plan import Plan
        fake = mock.Mock()
        fake.available.return_value = True
        fake.plan.return_value = Plan(reply="local", source="llm")
        with mock.patch("app.core.assistant.LLMPlanner", return_value=fake) as factory:
            s = Settings(commands_enabled=True, ai_provider="ollama", ollama_model="qwen2.5:3b")
            AssistantCore(s, backend=FakeBackend(), llm=None, activity=ActivityLog(to_file=False)).handle_text(
                "gibberish the parser cannot parse xyz")
        self.assertEqual(factory.call_args.kwargs["model"], "qwen2.5:3b")
        self.assertEqual(factory.call_args.kwargs["provider_name"], "ollama")


if __name__ == "__main__":
    unittest.main()