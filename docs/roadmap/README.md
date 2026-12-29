# quant-trading-workbench 项目路线图

本文记录 Quant Trading Workbench 尚未完成的主要工作、实施顺序和验收边界。状态以当前代码和真实运行证据为准；workflow、脚本或 PR 的存在本身不等于生产 gate 已经发生。

## 当前状态总览

| 阶段 | 工作内容 | 状态 | 当前说明 |
| --- | --- | --- | --- |
| M0 | monorepo 基础和协作规则 | 已完成 | 根目录治理、目录边界、手动质量检查和独立 PR/worktree 规则已建立 |
| M1 | Dashboard 历史导入 | 已完成 | 代码位于 `apps/dashboard/`，由本仓库构建和部署 |
| M1 | Niu Men 历史导入 | 已完成 | 源码、测试和 producer 位于 `packages/niu-men-line-strategy/`；旧仓库已冻结，runtime authority 已随 M6 切换到 monorepo |
| M2 | `research-core` 共享包 | 已完成 | canonical Niu Men contract、generic strategy snapshot、fixture 和校验工具已进入共享包 |
| M2b | 跨策略快照契约 | 已完成 | `trading_research.strategy_snapshot.v1` 已落地，Niu Men 保留旧 wire adapter，R-Breaker 有 generic producer/consumer |
| M3 | Python workspace 和 package 依赖 | 已完成 | 根 `uv.lock` 是唯一锁文件，成员通过 uv workspace 统一解析 |
| M4 | 研究快照自动发布 | 已完成 | Niu Men publisher 与 R-Breaker artifact→generator→独立 snapshot PR 链路均已进入 `main`；R-Breaker 已完成一次真实 Tushare publication |
| M5 | 实时行情服务 | [测试与部署验收](#m5完成实时行情运行时) | 分别核对模拟故障、Redis 集成和跨进程恢复证据。 |
| M6 | runtime cutover | 已完成 | 手动 authoritative run #38917305897 在 SHA `601819b9c574010da62ec626b427f230734a13c0` 上通过；Pages 与 Cloudflare Worker 均返回非空数据，`generatedAt` 为 2026-10-16。工作日 schedule 已设为 authoritative；本封闭实验不要求五天观察 |
| M6b | legacy freeze / retirement | 已完成 | 两个旧仓库已冻结并归档；GitHub 代码搜索、本机 cron、落盘/已加载 systemd 单元和仓库 self-hosted runner 均未发现实际调用方。旧 `wu-t0` Worker 的 Workers 与预览入口已关闭；旧 GitHub Pages 页面按用户选择继续公开。新的 authoritative Worker 保持启用 |

## 已完成能力

当前 `main` 已具备：

- Dashboard 位于 `apps/dashboard/`
- 盘前概览、日内工作台和策略研究三个一级区域
- editorial research UI：暖白/深色研究主题、分隔线布局和更克制的 ECharts palette
- A 股/ETF 静态行情链路、港股兼容层和美股历史 bars 接入
- Dashboard 默认标的宝莱特、AAPL、MSFT、NVDA、TSLA；`--codes` 支持显式传入任意带市场标记的美股 ticker
- 日线、分时、ATR、VWAP、ORB、KMeans 支撑阻力和交易风格展示
- `data.json` 静态 fallback
- Niu Men `research_snapshot.v1/v2` parser/adapter
- `trading_research.strategy_snapshot.v1` generic strategy envelope
- R-Breaker 策略、输入 artifact 校验、snapshot generator、前端 registry，以及独立 strategy target publisher/workflow
- Cloudflare Workers Static Assets 部署
- Playwright PNG 图表导出和 `trading_research.chart_export.v1` manifest
- Alpaca 美股实时 collector、内存 QuoteStore、HTTP quote API 和 WebSocket overlay
- Alpaca US daily/1-minute historical provider、`GET /v1/bars/{symbol}` 和 Dashboard `market_compat` 映射
- Redis latest quote、Pub/Sub、collector heartbeat、runtime wiring，以及原子 monotonic quote write
- HK/US market metadata、币种和时区支持
- M6 shadow runtime candidate 校验、runtime manifest 和 evidence artifact
- 可直接部署的静态 demo 快照，当前包含宝莱特和 TSLA 的日线、分时与指标数据
- cross-repository research artifact token gate
- 静态资产校验、部署检查、前端测试、Python 测试和 foundation check

## 发布记录与待验收事项

### M4：真实多策略发布（已完成）

R-Breaker 生产发布代码链路已经进入 `main`，目标保持为所有策略通过明确 target 发布，不允许一个策略覆盖另一个策略的静态文件。

当前路径：

```text
Niu Men snapshot artifact
        ↓
shared publisher
        ↓
apps/dashboard/web/public/research.json

R-Breaker input artifact
        ↓
R-Breaker artifact validation
        ↓
generate_rbreaker_snapshot
        ↓
trading_research.strategy_snapshot.v1
        ↓
shared publisher (strategy_id=r-breaker)
        ↓
apps/dashboard/web/public/rbreaker-research.json
```

R-Breaker 已完成一次真实 Tushare publication，当前发布链路包括：

1. 使用真实 `trading_research.rbreaker_input.v1` artifact，文件大小和 SHA-256 校验通过。
2. generator 产出 generic snapshot 并记录 producer run id 与 input hash。
3. publisher 校验 schema、strategy identity、quality 和 provenance，并只修改 `rbreaker-research.json`。
4. 原始 minute bars 不进入 Git。
5. [2026-08-27 发布快照](https://github.com/runchengxie/quant-trading-workbench/blob/4ae42ad15ce42df15af8123f817f1b2fd42351e3/apps/dashboard/web/public/rbreaker-research.json)记录了 Tushare 来源、运行标识及输入摘要。发布前的检查要求见 [`rbreaker-publication-verification-note.md`](../superpowers/specs/2026-08-27-rbreaker-publication-verification-note.md)，该说明本身没有记录检查通过。

### M5：完成实时行情运行时

已经进入 `main` 的能力包括：

- CN/HK/US symbol 与 market metadata
- 港股历史日线和近期分钟兼容层
- Alpaca StockDataStream 美股实时采集
- [进程内存与 Redis 存储选择](../capabilities/market-data-and-chart-export.md#实时行情服务)
- `GET /v1/quotes/{symbol}` 与 WebSocket quote stream
- Dashboard 实时价格 overlay、stale 标记和静态 fallback
- Alpaca US daily/1-minute historical provider 与 `GET /v1/bars/{symbol}`
- yfinance US daily/1-minute historical fallback，无 Alpaca key 时可用
- 同一页面的 A股/港股/美股筛选；没有对应快照时显示明确空态
- Dashboard `market_compat` US daily/minute 映射和缓存 fallback
- Redis latest state、fixed-channel Pub/Sub、collector heartbeat、finite heartbeat TTL
- Redis-side 原子 monotonic quote write 与 subscription failure cleanup

2026 年 12 月 29 日完成[本地分进程核验](../../apps/market-data-service/docs/runtime.md#本地核验与剩余工作)。模拟采集器和 API 使用不同进程，连接独立的 Redis 7 实例。验证了首次快照、行情过期推送、采集器重新订阅、Redis 停止与重启、客户端重连及断线后释放订阅。前端价格函数在收到过期报价时回到静态价格。

部署环境还需逐项验收。

1. 核实实际采集器与 API 进程、各自的连接和心跳配置，检查监控能区分 Redis 不可用、心跳过期和近期采集失败。
2. 在获准的集成环境核验真实行情源断线、恢复、交易时段和休市状态。核实浏览器经部署网络收到过期标记、切回静态价格并能重新订阅。

静态 `data.json` 在 M5 完整稳定前继续是安全 fallback。

仓库内的静态 `data.json` 也承担公开 demo 的基础数据。当前快照包含宝莱特和 TSLA，数据允许滞后于最新交易日，但页面功能应保持可演示。Worker 不会在浏览器端自动调用 yfinance 或 Alpaca，更新数据需要重新生成快照并部署。

### 组合回放（独立于行情部署）

2026 年 12 月 29 日，[共享现金测试](../../packages/niu-men-line-strategy/tests/test_shared_cash.py)用五个模拟交易日核对了本地组合与 [Core 账户](https://github.com/runchengxie/quant-backtest-engine/blob/dfdb095a3928d9458e4582f5bfa58275c4d13d00/packages/core/src/quant_backtest_core/backtest/account_events.py)。初始资金 10,000 元，每手 100 股，单边佣金千分之一，滑点为零。两笔买单各想买 600 股，按代码顺序分别买入 600 股和 300 股。第一只股票跌停，次日才卖出。两边逐笔核对持仓、待卖数量、现金和净值，金额绝对误差不超过 1e-8 元。总佣金 18.18 元，清仓后剩 10,161.82 元。

工作台按信号计算数量，保留未成交的卖出意图。Core 对超出余额的订单直接拒绝。测试给 Core 指定成交和未成交时点，并在跌停当天保存和恢复账户。未安装 Core 时只运行本地对照。保留本地组合回放，后续接入前还要验证真实调用方如何传递订单、重试和恢复状态。

[止损重试测试](../../packages/niu-men-line-strategy/tests/test_stop_retry.py)补了两个会改写成交记录的情况。开盘跌停后，旧代码可能用低于次日最低价的旧止损价卖出。若两种退出信号都被挡住，单股回测还可能把旧止损带到新仓。现在重试按这只股票下一个可卖出的开盘价计算，平仓时清掉两种待卖状态。用旧版跑过这些情形的研究需要从原始输入重算，保留原报告以便对照。

用组合研究脚本读取 8 只模拟股票的信号缓存，起始资金 100 万元，每手 100 股，单边佣金千分之一，滑点为零。首只买入 1,500 股，随后 6 只各买入 1,400 股，剩余现金 9,010 元，不够再买一手。首只跌停后缺一天行情，其余 6 只在这天卖出。首只恢复交易后按 98 卖出的样例和再次跌停后按 89 卖出的样例，6 天现金和净值逐日符合手算值。两次都使用预设信号，未验证实盘成交。

### M6：runtime cutover 已完成

手动 authoritative run #38917305897 已通过 candidate generation、validation、build、Cloudflare deploy 和 smoke；Pages 与 Worker 均提供非空数据，数据日期与候选一致。工作日 schedule 已切换为 authoritative。实验是封闭环境中的 Dashboard 快照实验，不要求连续五天观察，也不构成投资建议。完整记录见 [运行切换手册](../operations/runtime-cutover.md)。

### M6b：legacy retirement 已完成

两个旧仓库已于 2026-10-17 归档，旧 Dashboard Worker 的 `workers.dev` 与预览入口已在 Cloudflare 关闭并读回确认。旧 GitHub Pages 页面按用户选择保留公开；authoritative Worker 仍启用。调用方审计、合并记录与回滚边界见[退役记录](../operations/legacy-retirement.md)。归档会使旧仓库中的手动回滚 workflow 不再可运行。

## UI 设计改造

editorial research UI 已合并到 `main`。Dashboard 保留自己的业务内容和三段式信息架构，采用暖白研究底色、弱网格、细分隔线、减少圆角/阴影、蓝色结构强调、高密度研究表格以及更克制的 ECharts palette；深色主题和移动端无页面横向溢出已有浏览器回归覆盖。

UI 改造没有引入虚构的行业权重、市场 regime、打分或其他当前数据契约没有的内容，后续 UI 变更继续与 M5/M6 数据和运行时逻辑保持独立 PR 边界。

## 明确暂不做的事情

- 不把 `research-workspace`、`market-data-platform` 或 `etf-minute-fetcher` 作为 Git submodule 引入。
- 不把原始行情、完整 OOS 或 R-Breaker minute artifact 提交到 monorepo。
- 不在 R-Breaker publication PR 中修改策略逻辑或顺手做参数优化。
- 不把实时 tick 当作美股历史 provider。
- 不在没有真实 cutover/rollback 证据前停用或 archive 旧仓库。

## 相关文档

- [项目结构说明](../architecture/project-structure.md)
- [行情与图表导出能力](../capabilities/market-data-and-chart-export.md)
- [Runtime cutover runbook](../operations/runtime-cutover.md)
- [研究快照](../../apps/dashboard/docs/research-snapshot.md)
- [R-Breaker production publication design](../superpowers/specs/2026-08-27-rbreaker-production-publication-design.md)
