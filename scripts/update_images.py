# -*- coding: utf-8 -*-
"""YouMind 素材增量更新（plan / apply 两种模式，在 GitHub Actions 上运行）。

plan  ：只对比清单，产出 plan.json（新增/删除/变更数量、预估大小与时长），不下载图片。
apply ：只下载新增图片，打包 delta zip，更新 manifest.json，发 Release。

基线：仓库根目录的 manifest.json（上一次 apply 的完整清单）。
"""
import argparse
import glob
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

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


def collect(ref_dir):
    items = []
    seen = set()
    for f in sorted(glob.glob(os.path.join(ref_dir, "*.json"))):
        if f.endswith("manifest.json"):
            continue
        category = os.path.splitext(os.path.basename(f))[0]
        for rec in json.load(open(f, encoding="utf-8")):
            urls = rec.get("sourceMedia") or []
            if not urls or urls[0] in seen:
                continue
            seen.add(urls[0])
            items.append({
                "id": rec.get("id") or hashlib.md5(urls[0].encode()).hexdigest()[:16],
                "category": category,
                "url": urls[0],
                "title": rec.get("title") or "",
                "description": rec.get("description") or "",
                "content": rec.get("content") or "",
                "need_reference": bool(rec.get("needReferenceImages")),
            })
    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--refs", required=True)
    ap.add_argument("--mode", choices=["plan", "apply"], default="plan")
    ap.add_argument("--out", default="images")
    args = ap.parse_args()

    old = []
    if os.path.isfile("manifest.json"):
        try:
            old = json.load(open("manifest.json", encoding="utf-8"))
        except Exception:
            old = []
    old_ok = [x for x in old if x.get("status") == 200 and x.get("url")]
    # 对比基线用“所有出现过的 URL”（含历史失败项），否则失效图会每次都被当成新增
    old_urls = {x["url"] for x in old if x.get("url")}
    old_by_url = {x["url"]: x for x in old_ok}
    avg = (sum(x.get("bytes", 0) for x in old_ok) / max(len(old_ok), 1)) or 150_000

    new_items = collect(args.refs)
    new_urls = {x["url"] for x in new_items}
    added = [x for x in new_items if x["url"] not in old_urls]
    removed = [x for x in old_ok if x["url"] not in new_urls]
    changed = [x for x in new_items
               if x["url"] in old_by_url and old_by_url[x["url"]].get("title") != x.get("title")]

    added_bytes = int(len(added) * avg)
    # 本地：下载 ~5MB/s + 解压/入库约 2 分钟；Actions 侧固定 2~4 分钟
    local_min = max(1, round(added_bytes / 1024 / 1024 / 5 + 2))
    plan = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total": len(new_items),
        "baseline_total": len(old_ok),
        "added": len(added),
        "removed": len(removed),
        "changed": len(changed),
        "added_bytes_estimate": added_bytes,
        "avg_bytes": int(avg),
        "estimated_local_minutes": local_min,
        "estimated_actions_minutes": 3 if added else 2,
        "categories": sorted({x["category"] for x in added}),
    }
    if args.mode == "plan":
        # 预检不携带明细，保持 plan.json 很小
        json.dump(plan, open("plan.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(json.dumps(plan, ensure_ascii=False, indent=2), flush=True)
        print("plan 模式：不下载图片，结束", flush=True)
        return

    if not added:
        print("没有新增图片，生成空增量包", flush=True)

    # ---- apply：只下载新增图片 ----
    os.makedirs(args.out, exist_ok=True)
    records = []
    done = {"ok": 0, "fail": 0, "bytes": 0}
    started = time.time()

    def work(item):
        ext = os.path.splitext(item["url"])[1].lower()
        if ext not in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
            ext = ".jpg"
        name = hashlib.md5(item["url"].encode()).hexdigest()[:16] + ext
        folder = os.path.join(args.out, item["category"])
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        ok, payload, ctype = fetch(item["url"])
        if ok:
            with open(path, "wb") as fh:
                fh.write(payload)
            return {**item, "file": f"{item['category']}/{name}", "bytes": len(payload),
                    "type": ctype, "status": 200}
        return {**item, "file": None, "bytes": 0, "type": "", "status": 0, "error": payload}

    if added:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            futures = [pool.submit(work, it) for it in added]
            for i, fut in enumerate(as_completed(futures), 1):
                r = fut.result()
                records.append(r)
                if r["status"] == 200:
                    done["ok"] += 1
                    done["bytes"] += r["bytes"]
                else:
                    done["fail"] += 1
                if i % 200 == 0 or i == len(added):
                    print(f"[{i}/{len(added)}] 成功 {done['ok']} 失败 {done['fail']} "
                          f"| {done['bytes']/1024/1024:.1f}MB | {time.time()-started:.0f}s", flush=True)

    # 合并完整清单：旧记录 + 新增成功记录
    merged = [x for x in old_ok] + [r for r in records if r["status"] == 200] \
             + [r for r in records if r["status"] != 200]
    for x in merged:
        if x["url"] not in new_urls:
            x["removed"] = True
    json.dump(merged, open("manifest.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"manifest 更新：{len(old_ok)} → {len(merged)} 条", flush=True)

    # 打包增量（只含本次新增的图片）
    if os.path.isdir(args.out):
        import subprocess
        if os.path.isfile("delta-images.zip"):
            os.remove("delta-images.zip")
        subprocess.run(["zip", "-r", "-q", "../delta-images.zip", "."], cwd=args.out, check=False)
        size = os.path.getsize("delta-images.zip") if os.path.isfile("delta-images.zip") else 0
        print(f"增量包 {size/1024/1024:.1f}MB", flush=True)
    plan["downloaded"] = done["ok"]
    plan["downloaded_bytes"] = done["bytes"]
    # 成功项明细（本地入库用，通常很小）
    plan["added_items"] = [r for r in records if r["status"] == 200]
    json.dump(plan, open("plan.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"plan.json 写入 {len(plan['added_items'])} 条明细", flush=True)


if __name__ == "__main__":
    main()
