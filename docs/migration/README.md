# Trading Dashboard 迁移路线图

本页保留迁移时的方案和实施记录。当前阶段与验收进度见[项目路线图](../roadmap/README.md)，部署与回滚见[运行切换手册](../operations/runtime-cutover.md)。

Trading Dashboard 采用分阶段迁移方式，每个阶段都应通过独立 PR 审查，避免把历史导入、包结构调整、运行时切换和发布流程混成一次难以回滚的大改动。

## M0：monorepo 基础

目标：

- 建立根级治理规则和目标目录
- 记录源仓库与迁移边界
- 建立结构检查和最小 CI
- 明确外部基础设施不进入当前仓库

这一阶段已经完成。

## M1：保留历史的源码导入

目标：

- 将 Dashboard 导入 `apps/dashboard/`
- 将 Niu Men 以独立 PR 导入 `packages/niu-men-line-strategy/`
- 尽量保留可追溯 Git 历史和迁移期兼容入口
- 不在导入过程中顺便重写策略逻辑或研究契约

当前状态：

- Dashboard 已导入并由 monorepo 维护、测试和部署
- Niu Men 已从源提交 `1be7f725772fa824ce34e2bb833867cb4c3e9fcb` 完成保留历史的首批导入：策略源码、脚本、测试、schema、pyproject 和批准的文档已进入 `packages/niu-men-line-strategy/`
- 导入历史经过过滤审计，`artifacts/`、研究结果文档、源 CI、源 `uv.lock` 和敏感文件不在新增历史中
- Dashboard 与 Niu Men 的 runtime 和快照发布 authority 已切换到 monorepo；两个源仓库已冻结并归档
- 当前仓库没有 Git submodule 或 gitlink

首次导入的精确边界和审计记录见：

- [Dashboard 导入记录](dashboard-import.md)
- [Niu Men 导入记录](niu-men-import.md)

## M2：共享契约抽取

当时计划把研究快照的共享资产逐步迁移到以下位置。

```text
packages/research-core/
```

主要包括：

- JSON Schema
- 合同 fixture
- provenance 规则
- 小型、语言中立的校验工具

需要保持：

```text
niu_men.research_snapshot.v2
```

线协议兼容。

当前状态：

- `packages/research-core/` 已实现为最小可安装 package：canonical JSON Schema、fixture、结构校验和 provenance 规则
- 根目录、Dashboard 和 Niu Men 的兼容镜像由 `tests/test_research_contract_sync.py` 强制同步
- M3 已建立根 uv workspace，根 `uv.lock` 统一管理依赖。Niu Men 通过 workspace 依赖使用 `research_core`，`scripts/snapshot_contract.py` 保留为兼容 wrapper。Dashboard 当前没有直接使用共享包的需求

## M3：Python 包和运行时收敛

这一阶段原计划明确以下包依赖和运行入口。

```text
apps/dashboard -> packages/research-core
packages/niu-men-line-strategy -> packages/research-core
```

迁移期通过 `sys.path` 或兼容 wrapper 保留的入口，应在确认没有调用方后逐步删除。

Dashboard 当前使用 `src/trading_research/` 包结构。R-Breaker 的历史数据访问仍有独立入口，是否收敛到统一数据层应单独评估。根 `pyproject.toml` 和 `uv.lock` 已建立统一 workspace，M3 已完成。

## M4：CI 和发布切换

目标包括：

- 更完整的路径感知验证
- producer 与 consumer 的共享契约测试
- 稳定的研究快照发布流程
- Dashboard 数据生成、前端构建、部署和部署后检查
- 完成旧仓库维护权转移、冻结与归档

当前 monorepo 已经可以生成、校验并部署 Dashboard 快照。`Dashboard runtime report` 按工作日定时运行并部署到 authoritative Worker 与 GitHub Pages；研究 artifact 发布和其他部署 workflow 仍按各自流程手动触发。Niu Men 生产运行和快照发布已切换到 monorepo，详见[运行切换手册](../operations/runtime-cutover.md)。

## 当前权威边界

迁移后的职责分工如下。

- Dashboard 代码、测试、Web 构建和 Workers 部署由本 monorepo 维护
- Niu Men 研究代码、producer 和快照发布流程由本仓库维护；旧 `niu-men-line-strategy` 仓库已归档，只保留历史回溯资料
- `research-workspace`、`market-data-platform`、`etf-minute-fetcher` 继续作为外部基础设施，当前仓库没有 Git submodule
- Dashboard 快照切换和实时行情恢复分别验收。行情服务的配置方式见[行情与图表导出能力](../capabilities/market-data-and-chart-export.md)。

## 最近完成的维护

PR #7 已于 2026 年 8 月 26 日合并到 `main`，合并提交为 `7bd3740`。本次维护更新了 Dashboard 的 Python 锁文件，清除了 `pip-audit` 报告的已知漏洞，补充了静态资产和部署检查，完善了前端测试与构建流程，并加入了 PNG 图表导出。

该段记录 PR #7 合并时的依赖审计和验证状态。当前 workflow 的触发方式因任务而异：Dashboard runtime report 按工作日调度，研究发布及其他部署流程按需手动触发；详见运行切换手册和各 workflow 定义。

这个边界比简单写成 monorepo 是或不是唯一 source of truth 更准确，因为不同组件目前处在不同迁移阶段。

## 参考文档

以下计划记录当时的实施步骤，不能用来确定剩余任务或证明验收通过。

- [monorepo 设计](../superpowers/specs/2026-08-26-trading-research-dashboard-monorepo-design.md)
- [根级基础实施计划](../superpowers/plans/2026-08-26-monorepo-foundation.md)
- [Dashboard 导入记录](dashboard-import.md)
- [Niu Men 导入记录](niu-men-import.md)
- [Niu Men M1 实施计划](../superpowers/plans/2026-08-26-m1-niu-men-import.md)
- [首次导入源 commit](source-commits.md)
- [2026-08-26 维护加固计划](../superpowers/plans/2026-08-26-maintenance-hardening.md)
