# A 股风险看板

[打开云端看板](https://liao2529635004-ship-it.github.io/macro-board/) · [查看云端更新进度](https://github.com/liao2529635004-ship-it/macro-board/actions/workflows/risk-board.yml)

## 刷新数据

在云端看板顶部点击「刷新数据」。页面先请求指数行情和全市场涨跌分布，再由 GitHub Actions 重新取数、计算并审核整份报告。保留页面即可等待新版自动载入。任务执行中，所有访客共用同一轮计算。自启动起 20 分钟内可复用已成功的结果。若审核失败，网页继续展示上一版，错误详情可从上方进度页查看。

- 每天北京时间 09:00、15:35 触发定时更新。实际发布时间取决于取数和审核耗时。
- 盘中试算使用未收盘的指数报价，页面会注明试算时间。信用灯使用月度社融，ETF 份额、两融和估值各有公布日期。刷新时间与各项观测日期可能不同。
- 两融余额及其占 A 股流通市值的比例按交易日展示，每个交易日各有一个观测值。默认显示近 60 个交易日，可切换至近 10 年，逐日查看余额、变动和占比。
- 收盘后若[上海黄金交易所每日行情](https://www.sge.com.cn/sjzx/quotation_daily_new)尚未更新，手动刷新会暂时隐藏未核齐的金银报价与金银比，标明待更新。下次成功取到当日行情时恢复。定时发布继续等待金银收盘数据。
- [原服务器入口](https://qxquantech.com/dashboard/risk) 单独运行，云端看板可独立使用。

### 美联储加息与三地定价

[查看信号灯](https://liao2529635004-ship-it.github.io/macro-board/mpqy6blpgusy/#fed-pricing) · [查看最新核验结果](https://liao2529635004-ship-it.github.io/macro-board/mpqy6blpgusy/fed.json)

- 本轮跟踪 [2027 年 1 月 27 日的 FOMC 会议](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm)。北京时间每天 16:30 由 Cloudflare Worker 请求一次云端刷新，复用已有的合并和审核流程。北京时间 2027 年 1 月 28 日 03:00 起，停止本次会前预警。原有 09:00 和 15:35 更新及访客重算也会检查本卡片。
- 从明确标注 [CME FedWatch](https://www.cmegroup.com/markets/interest-rates/cme-fedwatch-tool.html) 的公开财经报道核对概率分布。每一组必须合计约 100%。只使用当天引述触发灯号，保留原文时间和链接。前次为前一发布日期可用的对照。1 月、3 月和 4 月分别代表截至该次会议的利率分布，同一路径可能出现在多个期限中，概率不可相加。
- 卡片顶部给出 1 月加息的三地定价结论。每个市场须同时满足 1 月加息概率严格大于 95%、当地指数单日和近三个交易日累计涨跌幅均非负。美股须纳斯达克综合和标普 500 同时达标。数据不足时标明待核实。累计加息风险灯独立判断。
- 红灯为已披露期限中至少一项累计加息 50 个基点以上（含）的概率达到 10%。红灯优先，直接依据利率分布判断。行情缺失会在卡片标记。绿灯要求 1 月加息概率大于 95%，三地指数单日及近三个交易日均不跌。黄灯要求 1 月加息概率较前一发布日上升，且至少两地连续两个交易日下跌。美股两项指数须同时满足。其他情况观察或待核实。阈值是本看板的观察规则。
- 美债 2 年期、USD/CNH 和 1 个月 HIBOR 分别作为三地利率和汇率背景。各市场按当地时间筛除未收盘的日线。每项数据均有独立出处、日期和涨跌。页面不发送个人通知。
- 运行 `python cloud/test_fed.py` 可离线验证阈值、数据缺失、过期和概率解析。

### 刷新耗时与数据校验

- 行业行情、估值、两融、ETF、海外市场及美联储数据并行获取。同一轮的行情与利率数据由多个模块共用，分别按各自的观测日期规则计算。
- 四个核心指数保存原始日线。每轮从最后一条历史记录往前 60 个自然日开始重取，替换重合区间并补上新交易日。除可变动的末日外，重合行情如有修订、缺行或日期重复，自动重新下载完整历史。盘中试算不会写入该历史缓存。
- 查看工作流中 `Collect and audit` 的 `[perf]` 日志，可分别定位各数据源和整条流程的耗时。并发步骤的用时有重叠。首次构建、缓存失效或等待上游收盘公告时耗时会增加。
- 安装采集依赖后，在仓库根目录执行 `python tests/test_parallel_fetch.py` 可离线测试增量合并、历史修订、缓存损坏和网络中断。

### 维护云端刷新服务

Cloudflare Worker 配置和代码在 `infra/refresh/`。更新脚本后可在仓库根目录运行 `npx wrangler deploy -c infra/refresh/wrangler.jsonc`。服务通过单个 Durable Object 合并请求，固定调用本仓库 main 分支的看板工作流。浏览器只接收公开行情和任务状态。

用于触发工作流的细粒度令牌仅需本仓库的 Actions 读写权限和必需的 Metadata 只读权限。到期前，在 Cloudflare 的 Worker 设置中更新加密变量 `GH_DISPATCH`，或在终端中运行 `npx wrangler secret put GH_DISPATCH -c infra/refresh/wrangler.jsonc` 按提示输入。请勿把令牌写入仓库、网页或命令行参数。

## 在自己的电脑或服务器上部署

[下载完整部署包（ZIP，约 3 MB）](https://raw.githubusercontent.com/liao2529635004-ship-it/macro-board/main/downloads/risk-dashboard-20261203.zip)

解压后双击 `risk-dashboard/index.html` 即可查看随包快照，包含指数估值、两融日线和七组宽基 ETF 资金日历。此部署包的快照生成于 2026 年 12 月 3 日 11:22（北京时间）。

需要独立刷新数据时，在安装了 Docker 的机器上进入压缩包内含 `compose.yaml` 的目录，运行 `docker compose up -d --build`，然后在该机器打开 [本机看板](http://127.0.0.1:18742/dashboard/risk)。服务提供手动刷新和北京时间 09:00、15:35 定时更新。继续更新 ETF 资金日历需要填写自己的 Tushare Token。域名和 Cloudflare Tunnel 的配置见压缩包内的 `README.md`。
