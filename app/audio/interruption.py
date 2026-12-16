"""واجهة المقاطعة (Interruption) — تصميم فقط، بدون تنفيذ.

في مرحلة قادمة (TTS) سيتكلم NOVA. عندها يجب أن يستطيع المستخدم مقاطعته
بكلمة التنبيه أو بالنقر. هذا الملف يحدد العقد الذي ستلتزم به المراحل القادمة،
ولا يشغّل أي صوت الآن.

الاستخدام المستقبلي:
    manager.interruption = MyInterruptionHandler()
    # عند اكتشاف كلمة التنبيه أثناء "SPEAKING" يستدعي AudioManager:
    handler.on_interrupt(InterruptReason.WAKE_WORD)
"""
from __future__ import annotations

from enum import Enum
from typing import Protocol


class InterruptReason(str, Enum):
    WAKE_WORD = "wake_word"     # المستخدم قال كلمة التنبيه أثناء كلام NOVA
    USER_CLICK = "user_click"   # المستخدم نقر على الشخصية
    PRIVACY_ON = "privacy_on"   # تم تفعيل Privacy Mode


class InterruptionHandler(Protocol):
    """أي مكوّن سيتكلم لاحقًا (TTS) يطبّق هذه الدالة ويوقف كلامه فورًا."""

    def is_speaking(self) -> bool: ...

    def on_interrupt(self, reason: InterruptReason) -> None: ...


class NullInterruptionHandler:
    """التطبيق الافتراضي الآن: NOVA لا تتكلم، فلا يوجد ما يُقاطَع."""

    def is_speaking(self) -> bool:
        return False

    def on_interrupt(self, reason: InterruptReason) -> None:
        return None
