"""File 71: Gemini case script -> edge-tts -> case-file scenes (parallax) -> dark ambient music -> YouTube (unlisted by default).
DRY_RUN=true builds everything, writes preview/, uploads nothing and does not use up a topic."""
import asyncio, json, os, sys, shutil, subprocess
import numpy as np
import edge_tts
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kids_media as km
import case_visuals as cv
import case_generator as cg

VOICE = os.getenv("TTS_VOICE", "ar-EG-ShakirNeural")
RATE = os.getenv("TTS_RATE", "-5%")
PRIVACY = os.getenv("PRIVACY_STATUS", "unlisted")
DRY_RUN = os.getenv("DRY_RUN", "true").lower() == "true"   # safe default: no upload
UPLOAD_ONLY = os.getenv("UPLOAD_ONLY", "false").lower() == "true"  # publish the saved QA package, build nothing
MAKE_SHORT = os.getenv("MAKE_SHORT", "false").lower() == "true"
OUT = "out"; os.makedirs(OUT, exist_ok=True)


def dark_music(duration, path):
    """Tense low ambient pad, synthesized (no licensing)."""
    import wave
    sr = 44100; n = int((duration + 1) * sr); t = np.arange(n) / sr
    out = np.zeros(n)
    for f, a in ((55.0, .5), (82.4, .3), (110.0, .2), (130.8, .12)):
        out += a * np.sin(2 * np.pi * f * t + 0.3 * np.sin(2 * np.pi * 0.1 * t))
    pulse = (np.sin(2 * np.pi * 1.0 * t) > 0.97).astype(float)
    out += 0.25 * np.convolve(pulse, np.exp(-np.arange(sr // 2) / 4000.0) * np.sin(2 * np.pi * 55 * np.arange(sr // 2) / sr), mode="same")
    fade = int(3 * sr); out[-fade:] *= np.linspace(1, 0, fade)
    out = out / (np.max(np.abs(out)) + 1e-9) * 0.8
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes((out * 32767).astype("<i2").tobytes())
    return path


km.make_music = dark_music


async def tts_all(scenes):
    paths = []
    for i, s in enumerate(scenes):
        p = f"{OUT}/voice_{i:02d}.mp3"
        if os.path.exists(p) and os.path.getsize(p) > 1000: paths.append(p); continue
        for a in range(7):
            try:
                await edge_tts.Communicate(s["narration"], VOICE, rate=RATE).save(p); break
            except Exception as e:
                print("tts retry", i, a, e)
                if a == 6: raise
                await asyncio.sleep(min(60, 5 * (2 ** a)))
        paths.append(p)
        await asyncio.sleep(1.5)
    return paths


def youtube():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    creds = Credentials(None, refresh_token=os.environ["YT_REFRESH_TOKEN"], token_uri="https://oauth2.googleapis.com/token",
                        client_id=os.environ["YT_CLIENT_ID"], client_secret=os.environ["YT_CLIENT_SECRET"],
                        scopes=["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube"])
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds)


def upload(yt, path, title, desc, tags):
    from googleapiclient.http import MediaFileUpload
    body = {"snippet": {"title": title[:100], "description": desc, "tags": tags, "categoryId": "25", "defaultLanguage": "ar", "defaultAudioLanguage": "ar"},
            "status": {"privacyStatus": PRIVACY, "selfDeclaredMadeForKids": False}}
    req = yt.videos().insert(part="snippet,status", body=body, media_body=MediaFileUpload(path, chunksize=-1, resumable=True))
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    return resp["id"]


def qa_precheck(video_path, title, description, scenes, fact_check):
    """Fail-closed gate: nothing uploads unless the QA gate passes on this exact file.

    Raises SystemExit when the gate fails or cannot verify, so a broken check stops
    the upload instead of shipping an unchecked video.
    """
    import tempfile
    fc = fact_check or {}
    case_id = os.getenv("QA_CASE_ID", "").strip()
    if (fc.get("sources_verifiable") is False or fc.get("case_really_closed") is False
            or fc.get("key_facts_disputed") is True):
        status = "fail"
    elif case_id:
        # A documented case file carries the fact review for this episode; the gate
        # says so in its report instead of claiming a model run.
        status = "case_file"
    elif fc:
        status = "ok"
    else:
        status = "unavailable"
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
    gate = os.path.join(root, "qa", "qa_gate.py")
    cases = os.path.join(root, "qa", "cases.json")
    script_override = os.getenv("QA_SCRIPT_FILE", "").strip()
    if script_override:
        script_text = open(script_override, encoding="utf-8").read()
    else:
        script_text = "\n".join(s.get("narration", "") for s in (scenes or []))
    if not os.path.exists(gate):
        raise SystemExit(f"QA BLOCKED: مفيش بوابة جودة في {gate} — مفيش رفع")
    with tempfile.TemporaryDirectory() as td:
        sp = os.path.join(td, "script.txt")
        open(sp, "w", encoding="utf-8").write(script_text)
        dp = os.path.join(td, "desc.txt")
        open(dp, "w", encoding="utf-8").write(description or "")
        cmd = [sys.executable, gate, "--script", sp, "--description", dp,
               "--video", video_path, "--factcheck-status", status]
        if case_id:
            if not os.path.exists(cases):
                raise SystemExit(f"QA BLOCKED: QA_CASE_ID={case_id} لكن qa/cases.json مش موجود — مفيش رفع")
            cmd += ["--cases", cases, "--case-id", case_id]
        print("QA gate:", " ".join(cmd))
        if subprocess.run(cmd).returncode != 0:
            raise SystemExit("QA BLOCKED: البوابة رفضت أو مقدرتش تتحقق — مفيش رفع")


def brand_thumbnail(path):
    """Fixed channel branding on every thumbnail: top-left stamp plate and a red strip along the bottom edge."""
    from PIL import Image, ImageDraw
    im = Image.open(path).convert("RGB"); w, h = im.size
    d = ImageDraw.Draw(im)
    pw, ph = int(w * 0.26), int(h * 0.15)
    x0, y0 = int(w * 0.02), int(h * 0.03)
    d.rounded_rectangle((x0, y0, x0 + pw, y0 + ph), radius=14, fill=(14, 20, 34), outline=(176, 32, 38), width=5)
    d.rounded_rectangle((x0 + 8, y0 + 8, x0 + pw - 8, y0 + ph - 8), radius=10, outline=(176, 32, 38), width=2)
    f = cv._font(int(ph * 0.5)); t = cv._ar("الملف 71")
    bb = d.textbbox((0, 0), t, font=f)
    d.text((x0 + (pw - (bb[2] - bb[0])) / 2 - bb[0], y0 + (ph - (bb[3] - bb[1])) / 2 - bb[1]), t, font=f, fill=(190, 40, 46))
    d.rectangle((0, h - int(h * 0.025), w, h), fill=(176, 32, 38))
    im.save(path, quality=92)
    return path


def main():
    d = cg.generate_case(); scenes = d["scenes"]; title = d["title"]
    _t = d.get("_topic") or {}
    if _t.get("hook_override"): d["hook_title"] = _t["hook_override"]
    if _t.get("thumb_override"): d["thumbnail_text"] = _t["thumb_override"]
    if _t.get("title_override"): d["title"] = title = _t["title_override"]
    print("Case:", title, "| scenes:", len(scenes))
    audios = asyncio.run(tts_all(scenes))
    imgs = [cv.case_scene(i, s.get("on_screen"), s.get("kind"), s.get("date_label"), f"{OUT}/scene_{i:02d}.jpg") for i, s in enumerate(scenes)]
    base = cv.case_scene(0, "", "folder", "", f"{OUT}/thumb_base.jpg", big=True)
    thumb = km.make_thumbnail(base, d.get("thumbnail_text") or title, f"{OUT}/thumb.jpg")
    thumb = brand_thumbnail(thumb)
    dur = km.assemble(imgs, audios, f"{OUT}/case.mp4", (1280, 720), workdir=OUT, animate=True, title=d.get("hook_title") or title, captions=[s.get("narration", "") for s in scenes])
    print("video seconds:", round(dur))
    os.makedirs("preview", exist_ok=True); shutil.copy(thumb, "preview/thumb.jpg")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", f"{OUT}/case.mp4", "-vf", "fps=1/8,scale=320:-1,tile=4x3", "-frames:v", "1", "preview/contact.jpg"], check=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", f"{OUT}/case.mp4", "-vf", "scale=640:-2", "-c:v", "libx264", "-crf", "30", "-c:a", "aac", "-b:a", "64k", "preview/case_small.mp4"], check=True)
    json.dump({k: d[k] for k in ("title", "description", "tags", "sources", "scenes", "fact_check")}, open("preview/script.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    pl_id, pl_name = None, None
    try:
        pls = d.get("_playlists") or []
        idx = (d.get("_topic") or {}).get("playlist")
        if isinstance(idx, int) and 0 <= idx < len(pls) and isinstance(pls[idx], dict):
            pl_id, pl_name = pls[idx].get("id"), pls[idx].get("name")
        print("Playlist target:", pl_name or "none")
    except Exception as e:
        print("Playlist resolve failed (non-fatal):", e)
    src = "\n".join(f"- {s}" for s in ((d.get("_topic") or {}).get("sources_override") or d.get("sources", [])))
    extra = (d.get("_topic") or {}).get("desc_extra") or ""
    desc = d["description"] + ("\n\n" + extra if extra else "") + "\n\nالمصادر العامة:\n" + src + "\n\nهذا الفيديو إنتاج آلي: السرد الصوتي والمرئيات مولدة بالذكاء الاصطناعي اعتمادا على المصادر الموثقة المذكورة." + "\n\nاشترك لقضايا جديدة. #الملف_71"
    shutil.copy(f"{OUT}/case.mp4", "preview/case_full.mp4")
    json.dump({"title": title, "description": desc, "tags": d.get("tags", [])[:12],
               "pl_id": pl_id, "pl_name": pl_name, "topic": d.get("_topic"),
               "scenes": d.get("scenes"), "fact_check": d.get("fact_check")},
              open("preview/package.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("QA package saved: preview/case_full.mp4 + preview/package.json")
    if DRY_RUN:
        print("DRY_RUN: skipping upload; topic not used up; would add to playlist:", pl_name or pl_id or "none"); return
    qa_precheck(f"{OUT}/case.mp4", title, desc, scenes, d.get("fact_check"))
    yt = youtube()
    vid = upload(yt, f"{OUT}/case.mp4", title, desc, d.get("tags", [])[:12])
    print("Uploaded:", f"https://www.youtube.com/watch?v={vid}")
    cg.record_history(d["_topic"])
    try:
        from googleapiclient.http import MediaFileUpload
        yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(thumb, mimetype="image/jpeg")).execute(); print("Thumbnail set")
    except Exception as e:
        print("Thumbnail failed:", e)
    if pl_id:
        try:
            yt.playlistItems().insert(part="snippet", body={"snippet": {"playlistId": pl_id, "resourceId": {"kind": "youtube#video", "videoId": vid}}}).execute()
            print("Added to playlist:", pl_name or pl_id)
        except Exception as e:
            print("Playlist add failed (non-fatal):", e)


def upload_only():
    """Publish exactly the QA-approved artifact saved by an earlier build run (preview/package.json + case_full.mp4). No regeneration."""
    pkg = json.load(open("preview/package.json", encoding="utf-8"))
    print("Upload-only package:", pkg.get("title"), "| playlist:", pkg.get("pl_name") or "none")
    if DRY_RUN:
        print("DRY_RUN: would upload preview/case_full.mp4 as:", pkg.get("title")); return
    qa_precheck("preview/case_full.mp4", pkg["title"], pkg["description"],
                pkg.get("scenes", []), pkg.get("fact_check", {}))
    yt = youtube()
    vid = upload(yt, "preview/case_full.mp4", pkg["title"], pkg["description"], pkg.get("tags", [])[:12])
    print("Uploaded:", f"https://www.youtube.com/watch?v={vid}")
    if pkg.get("topic"):
        cg.record_history(pkg["topic"])
    try:
        from googleapiclient.http import MediaFileUpload
        yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload("preview/thumb.jpg", mimetype="image/jpeg")).execute(); print("Thumbnail set")
    except Exception as e:
        print("Thumbnail failed:", e)
    if pkg.get("pl_id"):
        try:
            yt.playlistItems().insert(part="snippet", body={"snippet": {"playlistId": pkg["pl_id"], "resourceId": {"kind": "youtube#video", "videoId": vid}}}).execute()
            print("Added to playlist:", pkg.get("pl_name") or pkg["pl_id"])
        except Exception as e:
            print("Playlist add failed (non-fatal):", e)


if __name__ == "__main__":
    try:
        upload_only() if UPLOAD_ONLY else main()
    except cg.FactCheckUnavailable as e:
        # Gate could not run (quota/network): log it, publish nothing, keep the run green so the
        # next scheduled run retries. A QA *refusal* still fails hard below.
        print("SKIPPED: fact-check gate could not run, nothing built or published this run ->", e)
        sys.exit(0)
    except Exception as e:
        print("FAILED:", e); sys.exit(1)
