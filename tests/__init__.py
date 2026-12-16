"""حزمة الاختبارات. يُنفَّذ هذا الملف قبل أي اختبار ويضبط بيئة آمنة:

* NOVA_TEST_MODE=1  ← SystemBackend يرفض أي إجراء حقيقي (تشغيل/إغلاق/كيبورد/ماوس/حذف/أوامر).
* NOVA_HOME مجلد مؤقت (باسم فيه مسافة) ← لا تلمس الاختبارات data/ أو logs/ الحقيقية.
* OPENAI_API_KEY يُزال ← لا اتصال شبكة بالخطأ.
اختبارات Windows الحقيقية في tests/windows_integration تعطّل الحارس صراحةً وبموافقة منك.
"""
import os
import tempfile

os.environ["NOVA_TEST_MODE"] = "1"
os.environ.setdefault("NOVA_HOME", tempfile.mkdtemp(prefix="nova test home "))
os.environ.pop("OPENAI_API_KEY", None)
