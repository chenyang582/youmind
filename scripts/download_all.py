# -*- coding: utf-8 -*-
"""全量下载 YouMind 提示词样张（在 GitHub Actions 的海外 runner 上运行）。

- 从 skill 仓库的 references/*.json 读取全部 sourceMedia[0]
- 按 URL 去重，下载到 images/<category>/<hash>.<ext>
- 生成 manifest.json（含中文类别 slug、标题、原始英文提示词、文件名）
- 失败重试 3 次，允许少量失败并记录
"""
import glob
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/122.0 Safari/537.36")
TIMEOUT = 30
RETRIES = 3
WORKERS = 16


def fetch(url):
    last = ""
    for _ in range(RETRIES):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Referer": "https://youmind.com/",
                "Accept": "image/avif,image/webp,image/*,*/*;q=0.8",
            })
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                data = r.read()
                if r.status == 200 and len(data) > 500:
                    return True, data, r.headers.get("Content-Type", "")
                last = f"HTTP {r.status}"
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
        except Exception as e:
            last = f"{type(e).__name__}: {str(e)[:60]}"
        time.sleep(1)
    return False, last, ""


def main():
    ref_dir, out_dir = sys.argv[1], sys.argv[2]
    items = []
    seen = {}
    for f in sorted(glob.glob(os.path.join(ref_dir, "*.json"))):
        if f.endswith("manifest.json"):
            continue
        category = os.path.splitext(os.path.basename(f))[0]
        for rec in json.load(open(f, encoding="utf-8")):
            urls = rec.get("sourceMedia") or []
            if not urls:
                continue
            url = urls[0]
            if url in seen:
                continue
            seen[url] = True
            items.append({
                "id": rec.get("id") or hashlib.md5(url.encode()).hexdigest()[:16],
                "category": category,
                "url": url,
                "title": rec.get("title") or "",
                "description": rec.get("description") or "",
                "content": rec.get("content") or "",
                "need_reference": bool(rec.get("needReferenceImages")),
            })
    print(f"待下载 {len(items)} 张（已按 URL 去重）", flush=True)

    os.makedirs(out_dir, exist_ok=True)
    manifest = []
    done = {"ok": 0, "fail": 0, "bytes": 0}
    started = time.time()

    def work(item):
        ext = os.path.splitext(item["url"])[1].lower()
        if ext not in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
            ext = ".jpg"
        name = hashlib.md5(item["url"].encode()).hexdigest()[:16] + ext
        folder = os.path.join(out_dir, item["category"])
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        ok, payload, ctype = fetch(item["url"])
        if ok:
            with open(path, "wb") as fh:
                fh.write(payload)
            return {**item, "file": f"{item['category']}/{name}", "bytes": len(payload),
                    "type": ctype, "status": 200}
        return {**item, "file": None, "bytes": 0, "type": "", "status": 0, "error": payload}

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = [pool.submit(work, it) for it in items]
        for i, fut in enumerate(as_completed(futures), 1):
            r = fut.result()
            manifest.append(r)
            if r["status"] == 200:
                done["ok"] += 1
                done["bytes"] += r["bytes"]
            else:
                done["fail"] += 1
            if i % 500 == 0 or i == len(items):
                elapsed = time.time() - started
                rate = i / max(elapsed, 1)
                print(f"[{i}/{len(items)}] 成功 {done['ok']} 失败 {done['fail']} "
                      f"| {done['bytes']/1024/1024:.0f}MB | {rate:.1f} 张/s | 已用 {elapsed/60:.1f} 分钟",
                      flush=True)

    manifest.sort(key=lambda x: (x["category"], x["id"]))
    with open(os.path.join(out_dir, "..", "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=1)
    print(f"完成：成功 {done['ok']} / 失败 {done['fail']} / 共 {done['bytes']/1024/1024:.1f}MB", flush=True)
    if done["ok"] == 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
