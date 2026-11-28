"""أسئلة السيارات من صور Commons (تحتاج pillow، نفس بيئة photos.py).

كل عنصر في sets.json ← cars يحدد بيده:
  file   اسم ملف Commons
  crop   [x, y, w, h] نسبي: الجزء اللي يظهر في السؤال (ليت، شبك، جنط...). بدونه تظهر الصورة كاملة
  masks  [[x, y, w, h], ...] نسبي على الصورة الأصلية: أماكن الشعار أو الكتابة اللي تنطمس
مع الجواب تظهر الصورة الأصلية كاملة بشعارها.
صورة السؤال تنحفظ جاهزة (mode = mask)، فما يتوسع القص مع التلميحات ويكشف الشعار قبل الجواب.
"""
import io

from PIL import Image, ImageDraw, ImageFilter

import wiki
from photos import webp


def hide(img: Image.Image, box) -> Image.Image:
    """يمسح مستطيل (شعار، لوحة، كتابة) ويعبيه من محيطه (inpainting).
    ما يستخدم أي بكسل من داخل المستطيل، فما يبقى أثر لشكل الشعار مثل التمويه."""
    import cv2
    import numpy as np
    W, H = img.size
    x0, y0 = int(box[0] * W), int(box[1] * H)
    x1, y1 = int((box[0] + box[2]) * W), int((box[1] + box[3]) * H)
    arr = cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR)
    mask = np.zeros(arr.shape[:2], np.uint8)
    mask[y0:y1, x0:x1] = 255
    out = cv2.inpaint(arr, mask, max(3, (x1 - x0) // 6), cv2.INPAINT_TELEA)
    # تمويه خفيف داخل المكان بس، عشان ما يطلع فيه خطوط من الحواف
    soft = cv2.GaussianBlur(out, (0, 0), max(1.5, (x1 - x0) / 25))
    feather = cv2.GaussianBlur(mask, (0, 0), 3).astype(np.float32)[..., None] / 255
    out = out * (1 - feather) + soft * feather
    # حبيبات بنفس خشونة المحيط، عشان المكان الممسوح ما يطلع أنعم من باقي السطح
    ring = cv2.dilate(mask, np.ones((9, 9), np.uint8)) - mask
    a = arr.astype(np.float32)
    hp = np.abs((a - cv2.GaussianBlur(a, (0, 0), 2))[ring > 0])
    grain = float(np.median(hp) * 1.48) if ring.any() else 0  # الوسيط ما يتأثر بحواف قريبة (ليت، مقبض)
    if grain > 0.5:
        rng = np.random.default_rng(0)
        out = out + rng.normal(0, min(grain, 6), out.shape[:2])[..., None] * feather
    out = np.clip(out, 0, 255).astype(np.uint8)
    return Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGR2RGB))


def cover(img: Image.Image, box) -> Image.Image:
    """يغطي مستطيل بلون واحد بزوايا ناعمة (مثل لوحة السيارة في أمثلة صاحب اللعبة). box = [x, y, w, h, "#لون"]"""
    W, H = img.size
    x, y, w, h, color = box[:5]
    if color == "clone":  # ينسخ نفس الصفوف من جنب المكان (مثل خطوط الشبك) بإزاحة أفقية box[5]
        x0, y0, x1, y1 = int(x * W), int(y * H), int((x + w) * W), int((y + h) * H)
        dx = int(box[5] * W)
        dy = int(box[6] * H) if len(box) > 6 else 0  # تعديل بسيط للميلان (الشبك مايل بالمنظور)
        out = img.copy()
        out.paste(img.crop((x0 + dx, y0 + dy, x1 + dx, y1 + dy)), (x0, y0))
        return out
    if color == "seamless":  # نسخ من جنب المكان بإزاحة box[5] مع دمج بواسون: يتبع تدرّج الإضاءة بدون حدود
        import cv2
        import numpy as np
        x0, y0, x1, y1 = int(x * W), int(y * H), int((x + w) * W), int((y + h) * H)
        dx = int(box[5] * W)
        dy = int(box[6] * H) if len(box) > 6 else 0
        a = cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR)
        patch = a[y0 + dy:y1 + dy, x0 + dx:x1 + dx].copy()
        mask = np.full(patch.shape[:2], 255, np.uint8)
        out = cv2.seamlessClone(patch, a, mask, ((x0 + x1) // 2, (y0 + y1) // 2), cv2.NORMAL_CLONE)
        return Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGR2RGB))
    if color == "vclone":  # نفس الفكرة بإزاحة عمودية box[5] (شبك خطوطه عمودية وفي نصه عمود)
        x0, y0, x1, y1 = int(x * W), int(y * H), int((x + w) * W), int((y + h) * H)
        dy = int(box[5] * H)
        out = img.copy()
        out.paste(img.crop((x0, y0 + dy, x1, y1 + dy)), (x0, y0))
        return out
    if color == "auto":  # لون المحيط (الوسيط) عشان يطلع مثل خلفية العلبة
        import numpy as np
        a = np.asarray(img.convert("RGB"))
        x0, y0, x1, y1 = int(x * W), int(y * H), int((x + w) * W), int((y + h) * H)
        p = 6
        ring = np.concatenate([a[max(0, y0 - p):y0, x0:x1].reshape(-1, 3), a[y1:y1 + p, x0:x1].reshape(-1, 3),
                               a[y0:y1, max(0, x0 - p):x0].reshape(-1, 3), a[y0:y1, x1:x1 + p].reshape(-1, 3)])
        color = tuple(int(v) for v in np.median(ring, axis=0))
    out = img.copy()
    ImageDraw.Draw(out).rounded_rectangle([x * W, y * H, (x + w) * W, (y + h) * H], radius=max(2, int(h * H * 0.12)), fill=color)
    return out


_REMBG = []


def silhouette(img: Image.Image) -> Image.Image:
    """ظل السيارة (لون واحد على أبيض) للسيارات المشهورة: السؤال الظل، والجواب نفس الصورة كاملة.
    يحتاج rembg (نموذج isnet-general-use ينزل أول مرة)."""
    from rembg import new_session, remove
    if not _REMBG:
        _REMBG.append(new_session("isnet-general-use"))
    import numpy as np
    from scipy import ndimage
    a = np.asarray(remove(img, session=_REMBG[0]).split()[3]) > 128
    a = Image.fromarray((ndimage.binary_fill_holes(a) * 255).astype("uint8"))  # الإطار الاحتياطي الأبيض ما يطلع فتحة
    out = Image.new("RGB", img.size, "white")
    out.paste((28, 28, 34), mask=a)
    return out


def build_cars(cfg, file_id, norm_letter):
    out = []
    import os
    pick = set(filter(None, os.environ.get("HRF_ITEMS", "").split(",")))  # HRF_ITEMS=id1,id2 يبني هذيلي بس
    for it in cfg["items"]:
        if pick and it["id"] not in pick:
            continue
        try:
            if it.get("url"):  # صورة من مصدر ثاني (مثل Open Food Facts للمنتجات)
                import urllib.request
                req = urllib.request.Request(it["url"], headers={"User-Agent": "Mozilla/5.0 (hrf-quiz-images)"})
                img = Image.open(io.BytesIO(urllib.request.urlopen(req, timeout=60).read())).convert("RGB")
                img.thumbnail((1280, 1280), Image.LANCZOS)
                ii = {"author": it["credit"], "license": it["license"], "license_url": it.get("license_url", ""),
                      "page": it["source"]}
            else:
                ii = wiki.image_info(it["file"], 1280)
            if not ii:
                print(f"  ✗ {it['answer']}: الملف مو موجود في Commons")
                continue
            if not it.get("url"):
                img = Image.open(io.BytesIO(wiki.download(ii["thumb"]))).convert("RGB")
        except Exception as e:  # noqa: BLE001  واحد فشل ما يوقف الباقي
            print(f"  ✗ {it['answer']}: {str(e)[:60]}")
            continue
        q = silhouette(img) if it.get("silhouette") else img
        for m in it.get("masks", []):
            q = cover(q, m) if len(m) > 4 else hide(q, m)
        if it.get("crop"):
            x, y, w, h = it["crop"]
            W, H = q.size
            q = q.crop((round(x * W), round(y * H), round((x + w) * W), round((y + h) * H)))
        ans = img
        if it.get("answer_file"):  # صورة جواب مختلفة (ملاحظة صاحب اللعبة: لا تعيد صورة السؤال)
            try:
                aii = wiki.image_info(it["answer_file"], 1280)
                ans = Image.open(io.BytesIO(wiki.download(aii["thumb"]))).convert("RGB")
                ii = {**ii, "author": f"{ii['author']} / {aii['author']}", "page": aii["page"]}
            except Exception as e:  # noqa: BLE001
                print(f"  ✗ {it['answer']}: صورة الجواب: {str(e)[:50]}")
                continue
        key = f"{cfg['key']}:{it['id']}"
        fid = file_id(key)
        out.append({
            "key": key, "category": cfg["category"], "question": it.get("question", cfg["question"]),
            "answer": it["answer"], "letter": norm_letter(it["answer"]), "difficulty": it["difficulty"],
            "clues": it["clues"],
            "files": {f"{fid}_q.webp": webp(q, 1280), f"{fid}_a.webp": webp(ans, 1280)},
            "image": {"file": f"images/{fid}_a.webp", "question_file": f"images/{fid}_q.webp", "mode": "mask"},
            "credit": ii["author"], "license": ii["license"], "license_url": ii["license_url"], "source": ii["page"],
        })
        print(f"  ✓ {it['answer']} ({it['id']})")
    return out
