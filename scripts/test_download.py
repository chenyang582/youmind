# -*- coding: utf-8 -*-
"""GitHub Actions 小批量测试：从 YouMind CDN 下载样张，验证海外 runner 能否直连源站。

只跑 23 条样本（去重后约 20 张），结果写到 test-images/_result.json。
"""
import hashlib
import json
import os
import time
import urllib.error
import urllib.request

SAMPLES = [
    ("app-web-design", "https://cms-assets.youmind.com/media/1788764291727_9tmu5d_HRTpOG5WUAAP29B.jpg"),
    ("app-web-design", "https://cms-assets.youmind.com/media/1788764291777_d7yul0_HRhngZ6bUAA3TJD.jpg"),
    ("app-web-design", "https://cms-assets.youmind.com/media/1788764293775_1uzw7b_HRd-SxAawAE07jJ.jpg"),
    ("comic-storyboard", "https://cms-assets.youmind.com/media/1794550851615_w1tinv_HW1ZQHBXsAA1CUS.jpg"),
    ("comic-storyboard", "https://cms-assets.youmind.com/media/1794032633474_wyp1xz_HWdh6ICWYAAdIzG.jpg"),
    ("comic-storyboard", "https://cms-assets.youmind.com/media/1791527771086_0hbhb9_HUHfP2eXUAEWiEk.png"),
    ("ecommerce-main-image", "https://cms-assets.youmind.com/media/1794637199445_tibafg_HXCEBrHboAATxm4.jpg"),
    ("ecommerce-main-image", "https://cms-assets.youmind.com/media/1794207468914_s6iqvy_HWmJh2nbcAA9lZC.jpg"),
    ("ecommerce-main-image", "https://cms-assets.youmind.com/media/1793859751424_79mng7_HWSrYGwXUAAKqyT.jpg"),
    ("game-asset", "https://cms-assets.youmind.com/media/1795846751294_d8z4er_HYIsaFAXUAAEBLb.jpg"),
    ("infographic-edu-visual", "https://cms-assets.youmind.com/media/1768962051381_l9uih4_537980579-6f29d32a-c786-40c4-bd5a-79c640737496.png"),
    ("infographic-edu-visual", "https://cms-assets.youmind.com/media/1763885651870_4szbai_G6VZiROagAAqsIh.jpg"),
    ("others", "https://cms-assets.youmind.com/media/1763886933714_5zqn1e_G6QBjQHbgAE3Yt_.jpg"),
    ("others", "https://cms-assets.youmind.com/media/1794896601966_r4l1vp_HXS5qqtXIAAtuzs.jpg"),
    ("poster-flyer", "https://cms-assets.youmind.com/media/1767455034932_ivuvu0_G9V-MszakAEAIBw.jpg"),
    ("profile-avatar", "https://cms-assets.youmind.com/media/1763889946850_689z0h_G23i3sJW0AASGUw.jpg"),
    ("youtube-thumbnail", "https://cms-assets.youmind.com/media/1794032634828_tx3jz7_HWZ0Hs3bEAA8Wuo.jpg"),
]

OUT = "test-images"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/122.0 Safari/537.36")


def fetch(url, timeout=30, retries=2):
    last = ""
    for attempt in range(retries + 1):
        started = time.time()
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Referer": "https://youmind.com/",
                "Accept": "image/avif,image/webp,image/*,*/*;q=0.8",
            })
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read()
                return {
                    "ok": True,
                    "status": r.status,
                    "bytes": len(data),
                    "type": r.headers.get("Content-Type", ""),
                    "seconds": round(time.time() - started, 2),
                    "data": data,
                }
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
        except Exception as e:
            last = f"{type(e).__name__}: {str(e)[:80]}"
        time.sleep(1)
    return {"ok": False, "error": last}


def main():
    os.makedirs(OUT, exist_ok=True)
    seen = set()
    results = []
    for category, url in SAMPLES:
        if url in seen:
            continue
        seen.add(url)
        name = hashlib.md5(url.encode()).hexdigest()[:10] + os.path.splitext(url)[1]
        r = fetch(url)
        item = {"category": category, "url": url, "file": name if r["ok"] else None}
        if r["ok"]:
            with open(os.path.join(OUT, name), "wb") as f:
                f.write(r["data"])
            item.update(status=r["status"], bytes=r["bytes"], type=r["type"], seconds=r["seconds"])
            print(f"OK   {category:<22} {r['bytes']//1024:>4}KB {r['seconds']}s")
        else:
            item["error"] = r["error"]
            print(f"FAIL {category:<22} {r['error']}")
        results.append(item)

    ok = sum(1 for x in results if x.get("status") == 200)
    summary = {
        "total": len(results),
        "success": ok,
        "failed": len(results) - ok,
        "total_bytes": sum(x.get("bytes", 0) for x in results),
        "avg_seconds": round(sum(x.get("seconds", 0) for x in results) / max(1, ok), 2),
        "runner": os.environ.get("RUNNER_NAME", ""),
        "results": results,
    }
    with open(os.path.join(OUT, "_result.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(f"\n成功 {ok}/{len(results)} | 平均 {summary['avg_seconds']}s | "
          f"共 {summary['total_bytes']/1024/1024:.1f}MB")


if __name__ == "__main__":
    main()
