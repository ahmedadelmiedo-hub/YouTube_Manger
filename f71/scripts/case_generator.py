"""Gemini script writer for 60-90s closed-case videos (Arabic). Public sources only, never accuses unconvicted people."""
import json, os, re, time, requests

TOPICS_FILE = os.getenv("TOPICS_FILE", "topics.json")
HISTORY_FILE = os.getenv("HISTORY_FILE", "history.json")
MODELS = [m.strip() for m in os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite,gemini-flash-latest,gemini-3.8-flash").split(",") if m.strip()]

class FactCheckUnavailable(RuntimeError):
    """The fact-check gate could not run (API quota, rate limit or network). The caller must skip publishing, not fail the run."""

KINDS = "folder, magnifier, clock, pin, scale, dna, document, handcuffs"


def load_json(p, default):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def next_topic(skip=()):
    t = load_json(TOPICS_FILE, {"queue": []})
    done = {h.get("id") for h in load_json(HISTORY_FILE, [])} | set(skip)
    if os.getenv("TOPIC_INDEX"):
        return t["queue"][int(os.getenv("TOPIC_INDEX"))], t.get("playlists", [])
    for q in t["queue"]:
        if q["id"] not in done and q.get("status") == "pending":
            return q, t.get("playlists", [])
    raise RuntimeError("topic queue is empty: add topics to topics.json")


def record_history(topic):
    h = load_json(HISTORY_FILE, [])
    h.append({"id": topic["id"], "title": topic["title"]})
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(h[-300:], f, ensure_ascii=False, indent=1)


def _call(model, prompt, key):
    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", params={"key": key}, timeout=180,
                      json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.6, "responseMimeType": "application/json"}})
    r.raise_for_status()
    return r.json()["candidates"][0]["content"]["parts"][0]["text"]


def _grounded(model, prompt, key):
    """Plain call with Google Search grounding (JSON is parsed from text)."""
    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", params={"key": key}, timeout=180,
                      json={"contents": [{"parts": [{"text": prompt}]}], "tools": [{"google_search": {}}], "generationConfig": {"temperature": 0.1}})
    r.raise_for_status()
    t = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
    return json.loads(re.search(r"\{.*\}", t, re.S).group(0))


def fact_check(data, key):
    """Second pass: audit every scene against web sources. Drops unverified scenes, refuses disputed or open cases."""
    lines = "\n".join(f"{i}: {s['narration']}" for i, s in enumerate(data["scenes"]))
    q = f"""أنت مدقق حقائق صارم. القضية: {data['_topic']['title']}. تحقق من كل جملة أدناه عبر البحث على الويب. أعد JSON فقط بالمفاتيح:
sources_verifiable (true/false: هل المصادر التالية موجودة فعلا ويمكن التحقق منها: {data.get("sources")}), case_really_closed (true/false: هل القضية مغلقة فعلا أم ما زالت مفتوحة أو مسروقات لم تُسترد)، key_facts_disputed (true/false: هل التواريخ أو الوقائع الأساسية متضاربة بين المصادر)، verdicts (قائمة عناصر {{i, ok, issue}} لكل مشهد؛ ok=false إذا كانت المعلومة غير مدعومة أو خاطئة أو مبالغ فيها أو مبالغة زمنية (مثل بين عشية وضحاها لحدث استغرق شهورا) أو كتبت اسم الشخص نفسه بصيغة عربية مختلفة عن باقي السكريبت)، notes (سطر واحد).
المشاهد:
{lines}"""
    last = None
    writer_key = key
    # Try the dedicated fact-check key first, then fall back to the writer key, so one exhausted
    # quota does not stop the gate (a 429 on one key is not a verdict on the case).
    keys = [k for k in dict.fromkeys([os.getenv("GEMINI_FACTCHECK_KEY"), writer_key]) if k]
    for model in [m.strip() for m in os.getenv("FACTCHECK_MODELS", "gemini-2.5-flash").split(",") if m.strip()]:
      for ki, key in enumerate(keys):
        for t in range(3):
            try:
                try:
                    v = _grounded(model, q, key)
                except requests.HTTPError as ge:
                    # Web-search grounding is a separate (often exhausted/paid) quota. A 429/404 on
                    # grounding is not a verdict on the case, so retry the same audit without search
                    # and mark it so the package shows the gate ran ungrounded.
                    if ge.response is not None and ge.response.status_code in (400, 404, 429):
                        print(f"[factcheck:{model} key{ki+1}] grounding unavailable ({ge.response.status_code}); retrying without web search")
                        v = _call(model, q, key)
                        v = json.loads(re.search(r"\{.*\}", v, re.S).group(0))
                        v["_grounding"] = False
                    else:
                        raise
                bad = {x["i"] for x in v.get("verdicts", []) if not x.get("ok", True)}
                data["fact_check"] = v
                if v.get("sources_verifiable") is False:
                    raise RuntimeError(f"fact-check: sources not verifiable: {v.get('notes')}")
                if v.get("case_really_closed") is False or v.get("key_facts_disputed") is True:
                    raise RuntimeError(f"fact-check refused case: {v.get('notes')}")
                if len(bad) > 2:
                    raise RuntimeError(f"fact-check: {len(bad)} scenes unsupported: {v.get('notes')}")
                if bad:
                    data["scenes"] = [s for i, s in enumerate(data["scenes"]) if i not in bad]
                    print("fact-check dropped scenes:", sorted(bad))
                return data
            except RuntimeError:
                raise
            except Exception as e:
                last = e; print(f"[factcheck:{model} key{ki+1}] {e}"); time.sleep(45 * (2 ** t))
    raise FactCheckUnavailable(f"fact-check could not run: {last}")


def generate_case():
    """Try topics in queue order; a refused case (fact-check or not closed) is skipped, never uploaded, and the next topic is tried."""
    skipped = []
    for _ in range(6):
        try:
            return _generate_case(skipped)
        except RuntimeError as e:
            msg = str(e)
            if os.getenv("TOPIC_INDEX") or not ((msg.startswith("fact-check:") or msg.startswith("fact-check refused")) and "could not run" not in msg or msg.startswith("case is not closed")) or not skipped_id_holder:
                raise
            print("SKIPPED topic", skipped_id_holder[-1], "->", msg[:200]); skipped.append(skipped_id_holder[-1])
    raise RuntimeError("six topics in a row were refused")


skipped_id_holder = []


def _generate_case(skip):
    key = os.environ["GEMINI_API_KEY"]
    topic, playlists = next_topic(skip)
    skipped_id_holder.append(topic["id"])
    prompt = f"""اكتب سكريبت فيديو قصير (60 إلى 90 ثانية) بالعربية الفصحى المبسطة عن قضية جنائية مغلقة وموثقة: {topic['title']}.
القواعد الصارمة: اعتمد فقط على وقائع منشورة علنيا وموثقة في مصادر موثوقة (أحكام قضائية، صحافة معروفة، وثائق رسمية). لا تخترع تفاصيل. إذا لم تكن متأكدا من معلومة فاحذفها أو قل "بحسب التقارير". لا تسمّ أي شخص لم تثبت إدانته بحكم نهائي، ويمكن ذكر المدانين بحكم نهائي والضحايا المعروفين علنا باحترام، بدون وصف مروّع. لا عنف تفصيلي ولا ألفاظ جارحة.
الدقة الإلزامية: اكتب اسم كل شخص أجنبي بصيغة عربية واحدة ثابتة هي المتداولة في الصحافة العربية (مثل سكيلينغ)، واستخدم الصيغة نفسها في السرد والنص على الشاشة والوصف بلا أي تغيير. لا مبالغة زمنية: إذا استغرق الحدث شهورا فقل «في شهور» ولا تقل «بين عشية وضحاها»، وإذا استغرق سنوات فاذكرها. الأحكام القضائية تُذكر بدقة: المدة وسنة الصدور، وأي تعديل لاحق بسنته وقيمته (مثل «خُفّض الحكم إلى 14 سنة في 2013») بدل عبارات عامة مثل «تم تقليصه لاحقا». ممنوع منعا باتا أي حروف لاتينية في narration أو on_screen أو title أو hook_title أو thumbnail_text لأن خط الرسم العربي يُسقطها: اكتب الاختصارات منطوقة بالعربية (سي آي إيه بدل CIA، أف بي آي بدل FBI، أسوشيتد برس بدل AP) والمبالغ بالعربية (2.5 مليون دولار بدل $2.5M). الوصف والوسوم والمصادر يجوز فيها اللاتيني.
إلزامي: يجب أن يحتوي السكريبت على 3 تفاصيل محددة على الأقل (تواريخ أو سنوات أو أرقام أو أسماء مدانين بحكم نهائي)، ولا تكتب كلاما عاما. اذكر فقط مصادر حقيقية تتأكد من وجودها (حكم قضائي، جريدة، كتاب موجود فعلا)، وإذا لم تكن متأكدا من مصدر فلا تذكره.
البنية: مشهد 1 هوك قوي في أول 3 ثوان (سؤال أو مفارقة)، ثم ما حدث، ثم اللغز أو العقبة، ثم كيف انكشفت القضية أو اتحلت (الأدلة/التكنولوجيا)، ثم الحكم أو النتيجة، ثم خاتمة قصيرة بسؤال يشجع على التعليق.
8 إلى 10 مشاهد، كل مشهد من 12 إلى 24 كلمة. لكل مشهد: narration، on_screen (نص قصير أقل من 4 كلمات يظهر على الشاشة)، date_label (تاريخ أو سنة إن وجدت وإلا فارغ)، kind (واحد من: {KINDS})، 
رجّع JSON فقط بالمفاتيح: title (عنوان لا يزيد عن 60 حرفًا يبدأ باسم القضية أو أشهر عنصر فيها مثل «قضية ريا وسكينة: ...»، بلا تضليل ولا مبالغة ولا علامات تعجب)، description (3 أسطر: السطر الأول جملة واحدة مكتملة تلخص القضية باسمها وسنتها لأنه أول ما يظهر في البحث، ثم سطران بأهم الوقائع)، tags (8 كلمات)، hook_title (2 إلى 5 كلمات)، thumbnail_text (2 إلى 4 كلمات)، sources (قائمة 2 إلى 4 مصادر محددة: اسم الجريدة أو الكتاب أو الحكم مع المؤلف أو التاريخ، وليس مجرد اسم عام)، case_closed (true فقط إذا كانت القضية انتهت بحكم نهائي أو استرداد مؤكد، وfalse إذا كانت القضية ما زالت مفتوحة أو الوقائع الأساسية مختلف عليها)، scenes."""
    last = None
    for model in MODELS:
        for t in range(4):
            try:
                data = json.loads(re.sub(r"^```json|```$", "", _call(model, prompt, key).strip()).strip())
                scenes = [s for s in data["scenes"] if s.get("narration", "").strip()]
                if len(scenes) < 7:
                    raise ValueError("too few scenes")
                words = sum(len(s["narration"].split()) for s in scenes)
                if not 110 <= words <= 260:
                    raise ValueError(f"length off: {words} words")
                for s in scenes:
                    if s.get("kind") not in KINDS.replace(" ", "").split(","):
                        s["kind"] = "folder"
                data["scenes"] = scenes; data["_topic"] = topic; data["_playlists"] = playlists
                nums = sum(len(re.findall(r"\d+", (s.get("narration", "") + " " + (s.get("date_label") or "")))) for s in scenes)
                if nums < 3:
                    raise ValueError(f"too generic: only {nums} concrete numbers/dates")
                if data.get("case_closed") is False:
                    raise RuntimeError("case is not closed, refusing")
                return fact_check(data, key)
            except RuntimeError:
                raise
            except Exception as e:
                last = e; print(f"[gemini:{model}] {e}"); time.sleep(8 * (t + 1))
    raise RuntimeError(f"case generation failed: {last}")
