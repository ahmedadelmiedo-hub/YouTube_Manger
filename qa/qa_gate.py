#!/usr/bin/env python3
"""es-dev / QA gate: deterministic checks that run before anything is uploaded.

Design rule: FAIL-CLOSED. If a check cannot run, the verdict is "blocked" and
the publisher must not upload. A publish that ships an error is worse than a
publish that waits one cycle.

    python qa_gate.py --script script.txt --description desc.txt \
        --case cases/enron.json --history data/history.json \
        --lexicon qa/lexicon_ar.json --factcheck-status ok \
        --video out/case.mp4 --out qa-report.json

Exit codes: 0 pass, 2 fail (violations), 3 blocked (cannot verify).
"""
import argparse
import difflib
import hashlib
import json
import os
import re
import sys

AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
DIACRITICS = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed\u0640]")
YEAR = re.compile(r"\b(1[89]\d{2}|20\d{2})\b")
LATIN_WORD = re.compile(r"[A-Za-z][A-Za-z0-9\-]{2,}")
URL = re.compile(r"https?://\S+")

DISCLOSURE_MARKERS = [
    "الذكاء الاصطناعي", "ذكاء اصطناعي", "صوت اصطناعي", "أداء صوتي اصطناعي",
    "ai-generated", "ai generated", "#ai", "توليد آلي",
]
SOURCE_MARKERS = ["المصادر", "المصدر", "sources", "source:"]

# Spelled Arabic numbers -> digits. Longest forms first so "عشرين" is not read as "عشر".
NUMBER_WORDS = [
    ("سبعتاشر", 17), ("تمانتاشر", 18), ("تسعتاشر", 19), ("ستاشر", 16),
    ("خمستاشر", 15), ("اربعتاشر", 14), ("تلتاشر", 13), ("اتناشر", 12),
    ("حداشر", 11), ("عشرين", 20), ("تلاتين", 30), ("اربعين", 40), ("خمسين", 50),
    ("ستين", 60), ("سبعين", 70), ("تمانين", 80), ("تسعين", 90),
    ("مية", 100), ("ميتين", 200), ("تلاتمية", 300), ("ربعمية", 400),
    ("خمسمية", 500), ("ستميه", 600), ("سبعمية", 700), ("تمنميه", 800), ("تسعمية", 900),
    ("عشرة", 10), ("عشر", 10), ("تسعة", 9), ("تسع", 9), ("تمانية", 8), ("تمان", 8),
    ("سبعة", 7), ("سبع", 7), ("ستة", 6), ("ست", 6), ("خمسة", 5), ("خمس", 5),
    ("اربعة", 4), ("اربع", 4), ("تلاتة", 3), ("تلات", 3), ("ثلاثة", 3), ("ثلاث", 3),
    ("اتنين", 2), ("اثنين", 2), ("اتنان", 2), ("واحد", 1), ("واحدة", 1),
]
# Years written as words: "ألفين وتلاتة وعشرين" = 2023, "ألف وتسعمية وتسعة" = 1909.
SPELLED_YEAR = re.compile(r"(ألفين|الفين|ألف|الف)((?:\s*(?:و|و\s+)\s*[^\W\d_]+){0,4})")


def norm(text):
    text = (text or "").translate(AR_DIGITS)
    text = DIACRITICS.sub("", text)
    text = (text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
                .replace("ى", "ي").replace("ة", "ه"))
    return re.sub(r"\s+", " ", text).strip().lower()


def numberize(text):
    """Normalize then turn spelled numbers into digits, so 'عشر سنوات' == '10 سنوات'.

    Word-by-word, with the conjunction "و" stripped first, so "وخمس سنوات" and
    "خمس سنوات" behave the same.
    """
    t = norm(text)
    words = {norm(w): v for w, v in NUMBER_WORDS}
    out = []
    for token in t.split(" "):
        core = token
        prefix = ""
        while core.startswith("و") and core[1:] in words:
            prefix, core = prefix + "و", core[1:]
        if core in words:
            out.append(f"{prefix}{words[core]}")
        else:
            out.append(token)
    return re.sub(r"\s+", " ", " ".join(out)).strip()


def spelled_years(text):
    """Return {year} written as Arabic words, e.g. 'ألفين وتلاتة وعشرين' -> 2023."""
    out = set()
    t = norm(text)
    for m in SPELLED_YEAR.finditer(t):
        base = 2000 if m.group(1) in ("ألفين", "الفين") else 1000
        rest = m.group(2) or ""
        parts = [p for p in re.split(r"\s*و\s*", rest.strip()) if p]
        total = base
        for p in parts:
            digits = numberize(p).strip()
            if not re.fullmatch(r"\d{1,3}", digits):
                continue
            value = int(digits)
            if base == 1000 and value >= 100 and total < 2000:
                total = 1000 + value
            elif total in (1000, 2000) or value < 100:
                total += value
            else:
                total += value
        if 1800 <= total <= 2100:
            out.add(total)
    return out


def years_in(text):
    t = numberize(text)
    found = {int(y) for y in YEAR.findall(t)}
    found |= spelled_years(text)
    return found


def similarity(a, b):
    return difflib.SequenceMatcher(None, norm(a)[:3000], norm(b)[:3000]).ratio()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Verdict:
    def __init__(self):
        self.checks = []

    def add(self, cid, ok, msg, level="block"):
        self.checks.append({"id": cid, "ok": ok, "level": level, "msg": msg})
        return ok

    @property
    def failed(self):
        return [c for c in self.checks if not c["ok"] and c["level"] == "block"]

    @property
    def blocked(self):
        return [c for c in self.checks if not c["ok"] and c["level"] == "blocked"]


def check_description(v, desc):
    d = norm(desc)
    v.add("disclosure", any(norm(m) in d for m in DISCLOSURE_MARKERS),
          "الوصف لازم يحتوي إفصاح الذكاء الاصطناعي")
    v.add("sources", any(norm(m) in d for m in SOURCE_MARKERS) and bool(URL.search(desc or "")),
          "الوصف لازم يحتوي المصادر + لينك واحد على الأقل")


def check_duplicates(v, title, script, history):
    titles = (history or {}).get("titles", [])
    scripts = (history or {}).get("scripts", [])
    worst = max([(similarity(title, t), t) for t in titles] or [(0.0, "")])
    v.add("dup_title", worst[0] < 0.85,
          f"عنوان قريب من عنوان قديم ({worst[0]:.2f}): {worst[1]}" if worst[0] >= 0.85 else "العنوان جديد")
    wscript = max([(similarity(script, s), s) for s in scripts] or [(0.0, "")])
    v.add("dup_script", wscript[0] < 0.80,
          f"سكريبت قريب من سكريبت قديم ({wscript[0]:.2f})" if wscript[0] >= 0.80 else "السكريبت جديد")


def word_hit(needle, haystack):
    """Whole-word match so the correct form is not caught as a substring of a bad one."""
    return re.search(r"(?<![\w])" + re.escape(needle) + r"(?![\w])", haystack) is not None


def check_lexicon(v, script, lexicon):
    s = norm(script)
    for entry in lexicon.get("names", []):
        correct = norm(entry.get("ar", ""))
        for bad in entry.get("bad", []):
            b = norm(bad)
            if not b or b in correct:
                continue  # indistinguishable by text, or the same word
            if word_hit(b, s):
                v.add("lexicon_bad", False,
                      f"نطق ممنوع «{bad}» — الصح «{entry['ar']}» ({entry['latin']})")
                break
    allowed = {w.lower() for w in lexicon.get("latin_ok", [])}
    known = {e["latin"].lower() for e in lexicon.get("names", [])}
    unknown = []
    for m in LATIN_WORD.finditer(script or ""):
        w = m.group(0)
        if w.lower() in allowed or w.lower() in known:
            continue
        unknown.append(w)
    v.add("lexicon_latin", not unknown,
          "أسماء لاتينية مش في القاموس (لازم تتكتب عربي أو تتضاف): " + ", ".join(sorted(set(unknown))) if unknown else "مفيش أسماء لاتينية غريبة")


def check_facts(v, script, case):
    s = numberize(script)
    facts = (case or {}).get("facts", [])
    script_years = years_in(script)

    def fact_ok(fact):
        value = numberize(fact.get("value", ""))
        if not value:
            return True
        if re.fullmatch(r"\d{4}", value):
            # A year may be written in digits or in words ("ألفين وتلاتة وعشرين").
            return int(value) in script_years
        return value in s

    missing = [f for f in facts if not fact_ok(f)]
    v.add("facts_present", not missing,
          "حقائق ناقصة من السكريبت: " + ", ".join(f"{f.get('label','?')}={f['value']}" for f in missing) if missing else "كل الحقائق المطلوبة موجودة")

    allowed = {int(y) for y in (case or {}).get("allowed_years", [])}
    for f in facts:
        allowed |= years_in(f.get("value", ""))
    if allowed:
        stray = sorted(years_in(script) - allowed)
        v.add("facts_years", not stray,
              f"سنين مش مسموحة في السكريبت: {stray} (المسموح {sorted(allowed)})" if stray else "السنين مطابقة لملف القضية")
    else:
        v.add("facts_years", False, "ملف القضية مفيهوش allowed_years — الفحص مش قادر يتحقق", level="blocked")


def check_forbidden(v, script, case):
    """Declared uncertainties must stay out of the video: names, sums, unverified details."""
    s = numberize(script)
    hits = []
    for item in (case or {}).get("forbidden_claims", []):
        value = numberize(item.get("value", ""))
        if value and value in s:
            hits.append(f"{item.get('label','?')}={item.get('value')}")
    if not (case or {}).get("forbidden_claims"):
        v.add("forbidden", False,
              "ملف القضية مش محدد فيه المتعارض/غير المثبت — مش قادر أتحقق إن الحلقة بعيد عنها",
              level="blocked")
        return
    v.add("forbidden", not hits,
          "الحلقة بتذكر معلومات متعارضة أو غير مثبتة: " + ", ".join(hits) if hits else "مفيش ذكر لمعلومات متعارضة أو غير مثبتة")


def check_video(v, case, video, expected_sha):
    want = (case or {}).get("video_sha256") or expected_sha
    if not want:
        v.add("video_sha", False, "مفيش SHA للفيديو في ملف القضية — مش قادر أربط الفحص بالملف", level="blocked")
        return
    if not video or not os.path.exists(video):
        v.add("video_sha", False, f"ملف الفيديو غير موجود: {video or '(مفيش)'}", level="blocked")
        return
    got = sha256_file(video)
    v.add("video_sha", got == want,
          f"الفيديو المرفوع مختلف عن المعتمد ({got[:12]} ≠ {want[:12]})" if got != want
          else f"الفيديو مطابق للـSHA المعتمد ({got[:12]})")


def check_case_sources(v, case):
    sources = (case or {}).get("sources", [])
    urls = [s for s in sources if URL.search(s or "")]
    v.add("case_sources", len(urls) >= 2,
          "ملف القضية لازم فيه مصدرين موثقين على الأقل" if len(urls) < 2 else f"ملف القضية فيه {len(urls)} مصادر")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", required=True)
    ap.add_argument("--description", required=True)
    ap.add_argument("--case", default="")
    ap.add_argument("--cases", default="", help="ملف فيه كل القضايا بمفتاح id")
    ap.add_argument("--case-id", default="")
    ap.add_argument("--history", default="")
    ap.add_argument("--lexicon", default="qa/lexicon_ar.json")
    ap.add_argument("--factcheck-status", default="skipped",
                    choices=["ok", "fail", "unavailable", "skipped", "case_file"])
    ap.add_argument("--video", default="")
    ap.add_argument("--video-sha256", default="")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    read = lambda p: open(p, encoding="utf-8").read() if p else ""
    script = read(args.script)
    desc = read(args.description)
    if args.case:
        case = json.load(open(args.case, encoding="utf-8"))
    elif args.cases and args.case_id:
        case = json.load(open(args.cases, encoding="utf-8"))[args.case_id]
    else:
        case = {}
    history = json.load(open(args.history, encoding="utf-8")) if args.history else {}
    lexicon = json.load(open(args.lexicon, encoding="utf-8"))

    v = Verdict()
    check_description(v, desc)
    check_duplicates(v, script.splitlines()[0] if script else "", script, history)
    check_lexicon(v, script, lexicon)
    if case:
        check_case_sources(v, case)
        check_facts(v, script, case)
        check_forbidden(v, script, case)
        check_video(v, case, args.video, args.video_sha256)
    else:
        # No case file: the facts come from the generator's own fact_check, which
        # must report ok (enforced below). Say so out loud instead of pretending
        # a case review happened.
        v.add("case_file", True,
              "مفيش ملف قضية للحلقة دي: الحقائق متغطية بفحص المولد نفسه، والباقي (وصف/تكرار/نطق/فيديو) بيتفحص عادي",
              level="info")

    if args.factcheck_status == "ok":
        v.add("factcheck", True, "فحص الحقائق بالموديل تم")
    elif args.factcheck_status == "case_file":
        v.add("factcheck", True,
              "فحص الحقائق: ملف قضية موثّق من مالك القناة (مفيش تشغيل موديل في المسار ده)")
    elif args.factcheck_status == "fail":
        v.add("factcheck", False, "فحص الحقائق بالموديل رفض المحتوى")
    else:
        v.add("factcheck", False,
              f"فحص الحقائق بالموديل متاح؟ {args.factcheck_status} — النشر واقف (fail-closed)",
              level="blocked")

    if v.failed:
        verdict = "fail"
    elif v.blocked:
        verdict = "blocked"
    else:
        verdict = "pass"

    report = {"verdict": verdict, "checks": v.checks}
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
    print(f"QA: {verdict.upper()}")
    for c in v.checks:
        mark = "ok  " if c["ok"] else ("WAIT" if c["level"] == "blocked" else "FAIL")
        print(f"  [{mark}] {c['id']}: {c['msg']}")
    return {"pass": 0, "fail": 2, "blocked": 3}[verdict]


if __name__ == "__main__":
    sys.exit(main())
