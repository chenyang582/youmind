# youmind

YouMind 提示词库样张下载实验仓库。

- `.github/workflows/test-download.yml`：GitHub Actions 小批量测试
- `scripts/test_download.py`：从 YouMind CDN 下载 17 张样本，结果写入 `test-images/`

目标：验证 GitHub Actions 海外 runner 能否直连 `cms-assets.youmind.com`，
为后续全量下载 2.5 万张样张做准备。
