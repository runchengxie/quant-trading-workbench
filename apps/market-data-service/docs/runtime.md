# 运行配置与故障处理

## 配置项

| 环境变量 | 默认值 | 作用 |
| --- | --- | --- |
| `APCA_API_KEY_ID` | 空 | Alpaca key |
| `APCA_API_SECRET_KEY` | 空 | Alpaca secret |
| `ALPACA_DATA_FEED` | `iex` | Alpaca 行情源 |
| `MARKET_DATA_HISTORICAL_PROVIDER` | `auto` | 历史行情 provider：`auto`、`alpaca`、`yfinance` 或 `none` |
| `MARKET_DATA_SYMBOLS` | `sz300246` | 服务关注的标的 |
| `MARKET_DATA_QUOTE_MAX_AGE_SECONDS` | `15` | 报价过期阈值 |
| `MARKET_DATA_CORS_ORIGINS` | 空 | 允许浏览器跨 origin 访问 REST API 的显式 origin 列表，逗号分隔 |
| `REDIS_URL` | 空 | Redis runtime 地址 |
| `REDIS_HEARTBEAT_TTL_SECONDS` | `30` | collector 心跳有效期 |
| `MARKET_DATA_REQUIRE_COLLECTOR_HEARTBEAT` | `false` | API 未启动本地采集器时是否要求 Redis 中存在有效的外部采集心跳 |

没有设置 `REDIS_URL` 时，服务使用进程内存保存报价，适合本地开发。生产环境应配置 Redis，让 API、collector 和 WebSocket 共享同一份最新状态。

`MARKET_DATA_HISTORICAL_PROVIDER=auto` 在 Alpaca key 完整时使用 Alpaca，否则使用 yfinance。yfinance 不需要 key，只提供美股历史日线和近期分钟 bars，不提供本服务的实时 WebSocket 行情。设置为 `none` 可完全关闭历史 provider。

`MARKET_DATA_CORS_ORIGINS` 默认为空，因此不会额外开放跨 origin REST 访问。Dashboard 与行情服务不同源时，应填写 Dashboard 的完整浏览器 origin，例如 `https://trading.example.com`；多个 origin 用逗号分隔。只接受 `http://` 和 `https://` origin，通配符 `*` 会被拒绝。

## 运行状态

- `/healthz` 表示 API 进程能否响应。
- `/healthz.liveDataConfigured` 仅表示 Alpaca collector 已按凭据创建，不表示已经收到最新报价。
- `/readyz` 检查 Redis 连接和 collector 心跳，并返回 `200` 或 `503`。
- 报价超过过期阈值后标记为 `stale`，服务不会把它当作实时行情。
- Redis 连接失败时，collector 不应报告写入成功，API 应返回明确的不可用状态，Dashboard 继续使用静态数据。
- WebSocket 断开后，Dashboard 显示重连状态，并保留静态价格。
- 浏览器 health 请求失败或被 CORS 阻止时，Dashboard 把服务状态标记为“状态未知”；这只表示 health 未验证成功，不证明服务或 WebSocket 已宕机。

## 如何判断故障

API 与采集器同进程且启用 Redis 时，服务会检查采集器心跳。如果采集器在另一个进程运行，API 默认只检查 Redis 连接。要检查外部心跳，在 API 上设 `MARKET_DATA_REQUIRE_COLLECTOR_HEARTBEAT=true`，并让两端使用相同的 Redis 和心跳有效期。该开关不会启动采集器。API 无需配置行情凭据。此时 `/healthz` 仍如实显示本进程没有采集器。

`/readyz` 不能就绪时保留原有 JSON 字段和值域，返回 HTTP 503 和 `status=not_ready`。监控程序可读取响应头 `X-Market-Data-Reason`。

| 原因 | 含义 |
| --- | --- |
| `redis_unavailable` | Redis 连接或心跳读取失败。先查连接，再查采集器。 |
| `collector_stale` | 心跳缺失、格式无效、时间在未来或上次活动超过有效期。 |
| `upstream_stale` | 采集器仍有活动，但没有成功记录、成功时间在未来，或距上次成功已超过心跳有效期与两倍报价有效期中的较大值。 |

每次交易回调单独记录接受或失败的次数。失败和被拒绝的旧报价都不会推进 `lastSuccessAt`。心跳反映采集活动，每只股票仍按自身报价时间判断是否过期。没有交易时心跳也可能过期。休市时用 `/healthz` 检查进程存活，避免据此重启服务。

## Redis 数据

Redis 保存三类数据：

- 最新报价：按规范化标的保存。
- 报价发布：通过固定 Pub/Sub channel 通知 WebSocket 客户端。
- collector 心跳：使用有限 TTL，停止更新后自动过期。

报价写入使用时间戳单调校验，旧报价不能覆盖新报价。collector 和 FastAPI 必须分别创建自己的 Redis client，不能跨线程共享 async Redis client。

## 故障排查

1. 先访问 `/healthz`，确认 API 进程仍在运行。
2. 再检查 Redis URL、网络连接和权限。
3. 检查 collector 心跳是否在 TTL 内更新。
4. 检查 Alpaca 凭据、行情源权限和 `MARKET_DATA_SYMBOLS` 格式。
5. 检查 Dashboard 的 `VITE_MARKET_DATA_URL` 是否指向服务 origin。
6. 如果浏览器请求 `/healthz` 报跨域错误，检查 Dashboard origin 是否已加入 `MARKET_DATA_CORS_ORIGINS`。

## 本地核验与剩余工作

[Redis 7 集成工作流](../../../.github/workflows/market-data-integration.yml)使用独立实例。[集成测试](../tests/integration/)为每个用例分配单独的键前缀和订阅频道，只删除该用例写入的键。复核时仍使用专用测试实例。普通单元测试不需要 Redis。

2026 年 12 月 29 日在 Linux 上使用 Python 3.11、Redis 7.2.17 和模拟成交分进程核验。复核步骤如下。

1. 启动空的本地 Redis。API 使用独立进程，不配置行情凭据。关闭历史行情，要求外部心跳，心跳有效期设为 2 秒，报价有效期设为 1 秒。另一个进程用 `AlpacaCollector`、模拟行情流和同步 Redis 客户端写入报价。
2. 确认首条报价前 `/readyz` 报 `collector_stale`。写入第一条后，检查 REST 和 WebSocket 首次快照。断开模拟行情源并让它重新订阅。在新成交到达前，已有连接应收到同一报价的 `stale` 状态。持续发送时间更早的报价，确认最新价不变且 `/readyz` 报 `upstream_stale`。
3. 写入当前成交，确认报价和心跳恢复。仅停止本次测试用 Redis。核对 `/healthz` 返回 200，`/readyz` 和报价接口返回 503，WebSocket 以 1013 关闭。重建空实例，确认收到新成交前不会报告就绪，重连后能读到新快照。重复断开并检查订阅数回到初始值。
4. 将接收的报价依次交给 Dashboard 的 [价格函数](../../dashboard/web/src/liveQuote.ts)。模拟价格依次为 101、102、过期的 102、103 和 104。静态收盘价为 91 时，前端函数依次返回 101、102、91、103 和 104。

这次试验未连接真实行情源或部署服务。浏览器页面、部署网络、行情权限和交易时段内的恢复仍需另行验收。
