"""نتيجة المهمة للرفيق/البوابة (بلا Qt فتُختبر مباشرة)."""


def task_outcome_of(reply) -> str:
    """نتيجة المهمة للرفيق: لا نقول success إلا لخطة نُفِّذت فعلًا وانتهت كل خطواتها بنجاح ولم تُوقَف.
    الردود الحوارية/الأسئلة/«لم أفهم» (لم يُنفَّذ شيء) تعطي \"\" فلا بوابة ولا احتفال."""
    if not getattr(reply, "executed", False):
        return ""
    if getattr(reply, "stopped", False):
        return "cancelled"
    return "success" if getattr(reply, "success", False) else "failed"
