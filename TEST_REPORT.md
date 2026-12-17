# TEST_REPORT

---

## تقرير فحص فشل CI على Windows — 2026-12-17 (فرع fix/voice-profile-selection)

- **المدقق**: تدقيق NOVA 6.1.2 (جلسة إصلاح CI لـPR #1)
- **النظام**: GitHub Actions `windows-latest` · Python 3.12 · `python run_tests.py --report`
- **التشغيل الأول المرجعي**: run 49925248133 — **370 اختبارًا: 12 فشلًا، 6 تخطّي، 3 فشل متوقع**، والسكربتات الأصلية 110/110 نجحت.
- هذا القسم يوثّق **تحقيق الفشل والإصلاحات**؛ نتائج إعادة التشغيل بعد الإصلاح في جدول CI أدناه (تُحدَّث عند اكتمال البوابة).

### ملخّص الفشلات الـ12 وجذورها

| # | الاختبار الفاشل | السبب الجذري | الإصلاح (ملف / التزام) |
|---|---|---|---|
| 1-2 | test_typo_asks_for_confirmation, test_answer_in_the_middle_of_a_chain_resumes_the_rest | على عدّاء Windows يوجد اختصار «Google Chrome» حقيقي؛ «chrom» داخل «Google Chrome» سجّل 0.92 ≥ 0.9 فصار مطابقة «واثقة» ⇒ فتح صامت بلا سؤال تأكيد | installed.py: الاحتواء الجزئي صار 0.88 (مرشّح يُسأل عنه، لا فتح تلقائي) — commit 07e9d5c |
| 3-6 | test_clarification_flow_end_to_end, test_clarification_cancelled, test_stop_clears_pending_question, فحص توضيح Qt stub | نفس الجذر (1): سلسلة التوضيح كلها كانت تُتجاوز، ويسأل عن «Google Chrome» بدل «chrome» | installed.py: find() يفضّل تهجئة الفهرس المعروفة عند الشك ⇒ السؤال دائمًا «تقصد chrome؟» — commit 305f4d6 + اختبار انحدار جديد test_windows_ci_regressions.py — commit 84f98f3 |
| 7-8 | test_project_copy_in_odd_directory..., test_extracted_copy_in_odd_directory... | نسخ الشجرة أعاد تشغيل test_planner في مجلد غريب ⇒ انحدار نفس الفشلات (1-6) | يُصلَح تلقائيًا بالإصلاحين أعلاه |
| 9 | test_portable_flag_keeps_data_beside_exe | resolve() يوسّع مسار 8.3 المختصر (RUNNER~1) فتنكسر مطابقة EXE_DIR مع مجلد portable.flag | paths.py: إبقاء مسار EXE بصيغة النظام (normpath بلا resolve) — commit 80ef7ac |
| 10 | test_no_model_files_are_bundled | أرشيف الأدلة المحفوظ NOVA-6.1.2-wip.zip (5.8MB) صُنّف «نموذجًا مضمّنًا» | test_environment.py: استثناء الاسم الصريح مع إبقاء كل فحوصات النماذج — commit 5f04e18 |
| 11 | test_optional_keyring_roundtrip_never_requires_keyring_on_linux | اختبار غير حصين: افترض أن keyring غير متاح (صحيح على Linux فقط)؛ على Windows يعمل فيرجع True | test_secrets_and_ai.py: اختبار واعٍ بالمنصة (False بدون keyring؛ دورة كاملة معه) دون تعطيل أي وظيفة أمنية — commit cd3e23d |
| 12 | (إجمالي الفشلات المسجّلة 12) | حصة رفع Artifacts منتهية أخفت التقرير (تعليق CI: "Artifact storage quota has been hit") | يُطلَب تحديث سير العمل: طباعة TEST_REPORT.md في سجل المهمة + `continue-on-error` للرفع (محتوى جاهز في وصف PR #1؛ الالتزام يتطلب صلاحية workflow) |

### ما لم يُغيَّر عمدًا (قواعد التدقيق)

- لم يُعد بناء أي شيء من الصفر، ولم تُحذف ميزات، ولم تُستبدل تطبيقات بعناصر وهمية.
- لم يُلمس `NOVA-6.1.2-wip.zip`، ولم يُدمج PR #1، ولم يُعدّل `main`.
- كل بوابات الأمان محفوظة: لا تشغيل شيء من كلام المستخدم دون تأكيد، ولا إضعاف أي اختبار صلاحيات.
- السكربتات الأصلية 110/110 لم تتأثر.

### نتيجة البوابة بعد الإصلاحات

| التشغيل | الالتزام | الاختبارات | النتيجة |
|---|---|---|---|
| run 49925248133 (قبل الإصلاح) | b84726be | 370 | ❌ 12 فشلًا |
| (هذه البوابة — تُحدَّث عند اكتمالها) | ae9bf3a0 | 375 | ⏳ راجع PR #1 checks للحالة الرسمية |

---

# TEST_REPORT (التاريخي — Linux)

- التاريخ: 2026-11-30 00:44:30
- النظام: Linux-5.15.178-android13-8-00006-g0c6055fd2d8b-ab13363910-aarch64-with-glibc2.36  ·  Python 3.11.2
- هذا التقرير **مولَّد تلقائيًا** من نتائج التشغيل الفعلي بواسطة `python run_tests.py --report`.

## الأوامر التي نُفِّذت

```
python run_tests.py --report
  └─ unittest discover tests/unit  (NOVA_TEST_MODE=1)
  └─ python test_audio_flow.py / test_assistant_core.py / test_modules.py  (السكربتات الأصلية)
```

## نتائج اختبارات الوحدة (tests/unit)

| الملف | شغّلت | نجحت | فشلت | أخطاء | تخطّت | فشل متوقع (قيد موثّق) |
|---|---|---|---|---|---|---|
| test_bear3d | 13 | 13 | 0 | 0 | 0 | 0 |
| test_companion_memory_startup | 37 | 37 | 0 | 0 | 0 | 0 |
| test_environment | 18 | 18 | 0 | 0 | 0 | 0 |
| test_import_sprites | 6 | 0 | 0 | 0 | 6 | 0 |
| test_installed_and_multicommand | 12 | 12 | 0 | 0 | 0 | 0 |
| test_legacy_scripts | 3 | 3 | 0 | 0 | 0 | 0 |
| test_package_build | 20 | 20 | 0 | 0 | 0 | 0 |
| test_permissions_and_confirmation | 39 | 39 | 0 | 0 | 0 | 0 |
| test_personas_and_voice | 6 | 6 | 0 | 0 | 0 | 0 |
| test_planner | 21 | 21 | 0 | 0 | 0 | 0 |
| test_process_and_backend_safety | 17 | 17 | 0 | 0 | 0 | 0 |
| test_qt_logic_stubbed | 1 | 1 | 0 | 0 | 0 | 0 |
| test_release_tools | 18 | 18 | 0 | 0 | 0 | 0 |
| test_screen_game_privacy | 18 | 18 | 0 | 0 | 0 | 0 |
| test_secrets_and_ai | 35 | 35 | 0 | 0 | 0 | 0 |
| test_settings_migration | 29 | 29 | 0 | 0 | 0 | 0 |
| test_sprites | 21 | 19 | 0 | 0 | 2 | 0 |
| test_stop_and_recovery | 23 | 23 | 0 | 0 | 0 | 0 |
| test_wake_matching | 21 | 18 | 0 | 0 | 0 | 3 |
| test_windows_scripts | 8 | 8 | 0 | 0 | 0 | 0 |

**المجموع: 366 اختبارًا، فشل 0، أخطاء 0، تخطّي 8، فشل متوقع موثّق 3** (المدة 116.8 ثانية).
«الفشل المتوقع» = قيود معروفة قِيست وتُركت عمدًا (انظر `tests/unit/test_wake_matching.py`)؛ لو أُصلح أحدها سيظهر كـ«نجاح غير متوقع» لتنبّهك.

### الاختبارات المتخطّاة

- `tests.unit.test_import_sprites.Importer.test_cli_writes_loadable_sprites_and_enforces_limits` — numpy/opencv/pillow not installed (generation tools only)
- `tests.unit.test_import_sprites.Importer.test_fails_clearly_when_nothing_remains` — numpy/opencv/pillow not installed (generation tools only)
- `tests.unit.test_import_sprites.Importer.test_flat_background_removed_holes_kept_and_edges_clean` — numpy/opencv/pillow not installed (generation tools only)
- `tests.unit.test_import_sprites.Importer.test_grabcut_mode_returns_a_subject` — numpy/opencv/pillow not installed (generation tools only)
- `tests.unit.test_import_sprites.Importer.test_light_background_and_explicit_color` — numpy/opencv/pillow not installed (generation tools only)
- `tests.unit.test_import_sprites.Importer.test_real_alpha_is_preserved_and_not_re_keyed` — numpy/opencv/pillow not installed (generation tools only)
- `tests.unit.test_sprites.ReferenceLook.test_shipped_reference_bear_is_a_valid_transparent_static_sprite_for_every_state` — pillow not installed
- `tests.unit.test_sprites.ShippedAssets.test_sheets_are_really_transparent_and_not_a_rectangle` — pillow not installed

## السكربتات الأصلية (محفوظة كما هي)

| السكربت | الوصف | الفحوصات | النتيجة | الزمن (ث) |
|---|---|---|---|---|
| test_audio_flow.py | Phase 3.5 audio flow (headless) | 26/26 | ✅ نجح | 7.6 |
| test_assistant_core.py | Phase 4 core (legacy script) | 52/52 | ✅ نجح | 3.2 |
| test_modules.py | Phase 4 TTS/screen/game (legacy script) | 32/32 | ✅ نجح | 1.7 |

ملاحظة: منطق الواجهة اختُبر عبر **PySide6 وهمي** (`tests/helpers/qtstub`) في عملية منفصلة. هذا يكشف أخطاء التوصيل في بايثون فقط، وليس اختبار واجهة حقيقيًا.

## غير مُتحقَّق منه (يحتاج Windows حقيقيًا — لم يُشغَّل في بيئة التطوير)

بيئة التطوير كانت Linux بدون PySide6 وبدون شاشة أو ميكروفون أو لوحة مفاتيح. لذلك **لم يُختبر فعليًا**:

| المجال | ما لم يُتحقَّق منه |
|---|---|
| الواجهة | ظهور الدب، الشفافية، السحب والإفلات، حفظ الموضع، الحركات المرئية، لون/شكل زر STOP، قائمة Tray، حوار التأكيد |
| الرسم | شكل الدب الفعلي وحركاته (اختُبر فقط أن الكود لا يرمي استثناءً في كل حالة على رسّام وهمي) |
| الميكروفون | فتح الجهاز، الاستماع، كلمة التنبيه (Vosk)، التعرف على الكلام، أجهزة صوت متعددة |
| النطق | أصوات Windows (System.Speech) ومقاطعتها بقتل العملية |
| التحكم | pyautogui (كيبورد/ماوس)، pygetwindow، لقطة الشاشة، فتح وإغلاق البرامج الفعلي، سلة المحذوفات |
| Esc العام | قراءة GetAsyncKeyState فعليًا (اختُبر المنطق بمفتاح وهمي فقط) |
| قفل النسخة | msvcrt.locking على Windows (اختُبر fcntl على Linux فقط) |
| الشاشة | UI Automation (pywinauto) وOCR (Tesseract) |
| المسارات | تشغيل فعلي من مسار عربي/فيه مسافات على Windows (اختُبر على Linux بنسخة المشروع في مجلد كهذا) |
| السكربتات | تشغيل setup_windows.bat و run_nova.bat و check_setup.bat فعليًا في cmd.exe (فُحصت بالبايتات وبمدقّق صياغة ثابت فقط: CRLF، ASCII، الأقواس داخل الكتل، العناوين، علامات الاقتباس)، وكذلك اختيار py -3.12/3.11/3.10 |
| العمليات | `tasklist`/`taskkill` على Windows بلغات غير الإنجليزية (اختُبر فك الترميز والتحليل بمدخلات وهمية فقط) |
| الحافظة | أن clip.exe يفسّر BOM UTF-16 كما هو موثّق (اختُبر ما يُرسَل فقط) |
| كلمة التنبيه | الأداء على صوت حقيقي ونماذج Vosk الفعلية (اختُبر المنطق بمُعرِّف وهمي مبرمج) |
| بايثون | جُرِّب على 3.12.3 فقط. **3.13 و3.14 لم تُجرَّب إطلاقًا** (لا يوجد مفسّر ولا إنترنت لتنزيل المكتبات هنا): السكربت يقبلهما بتحذير ويثبت التوافق باستيراد فعلي (`check_setup.py --deps`) على جهازك |
| التبعيات على 3.14 | لم تُثبَّت أي تبعية هنا (PySide6/vosk/sounddevice/SpeechRecognition/pyautogui/pillow/pywinauto/pywin32): الحدود الدنيا في `requirements.txt` لـ3.14 مبنية على معرفتنا بإصدارات العجلات ولم تُتحقَّق |
| البوابة والدب الأرجواني | شكل الدب والبوابة وحركتهما والشفافية والسحب (اختُبر المنطق بالكامل والرسم على رسّام وهمي فقط). للمشاهدة: `tests\windows_integration\demo_companion.py` |
| الدب يخفي النافذة ويظهرها | إخفاء/إظهار النافذة الفعلي مع كلمة التنبيه وأيقونة Tray (اختُبر التوصيل بـQt وهمي) |
| التشغيل مع Windows | الكتابة الفعلية في HKCU Run (اختُبرت بسجل وهمي) |
| الحزم | **لم يُبنَ NOVA.exe ولا NOVA-Setup.exe ولا ZIP المحمول من PyInstaller/Inno Setup**: لا Windows ولا PyInstaller ولا Inno Setup هنا. اختُبرت أدوات الإصدار (ZIP، SHA-256، التحقق) على مجلد dist وهمي، والـspec و`.iss` بفحص ثابت فقط |
| الفحص الذاتي للنسخة المجمّعة | `NOVA.exe --selftest` لم يُشغَّل (يحتاج النسخة المبنية) |
| المثبّت | التثبيت الصامت والإزالة النظيفة وبدون صلاحيات مدير (اختبار جاهز: `InstallerRoundtrip`) |

للتحقق على جهازك: `python check_setup.py` ثم `set NOVA_WINDOWS_INTEGRATION=1` ثم `python run_tests.py --windows`.