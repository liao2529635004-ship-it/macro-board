# A 股风险看板

[打开在线看板](https://qxquantech.com/dashboard/risk) · [打开静态备用看板](https://liao2529635004-ship-it.github.io/macro-board/mpqy6blpgusy/)

## 在自己的电脑或服务器上部署

[下载完整部署包（ZIP，约 3 MB）](https://raw.githubusercontent.com/liao2529635004-ship-it/macro-board/main/downloads/risk-dashboard-20261203.zip)

解压后双击 `risk-dashboard/index.html` 即可查看随包快照，包含指数估值、两融日线和七组宽基 ETF 资金日历。此部署包的快照生成于 2026 年 12 月 3 日 11:22（北京时间）。

需要独立刷新数据时，在安装了 Docker 的机器上进入压缩包内含 `compose.yaml` 的目录，运行 `docker compose up -d --build`，然后在该机器打开 [本机看板](http://127.0.0.1:18742/dashboard/risk)。服务提供手动刷新和北京时间 09:00、15:35 定时更新。继续更新 ETF 资金日历需要填写自己的 Tushare Token。域名和 Cloudflare Tunnel 的配置见压缩包内的 `README.md`。
