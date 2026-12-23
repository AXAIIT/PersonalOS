# 币安现货历史行情归档

## 历史 K 线

`binance-spot-candles.sqlite3` 位于每个实例的 `DATA_ROOT`。归档过程只使用币安官方公开现货数据，无需密钥。原有 `binance-candles.sqlite3` 及日线归档仍可使用。看盘历史分页在完整覆盖查询窗口时优先复用新增档案，缺少区间则使用原有在线查询。

默认周期为 1 分钟，其余受支持原生周期通过 `--period` 选择。结束日期不包含当天，日期全部按 UTC 解释。省略起始日期时，从币安查询出每个交易对最早的该周期 K 线，并遵循复用代码的已知换标时间。当前 `--all` 使用币安交易中现货目录，历史已退市代码不在本次目录范围内。

```powershell
$env:PERSONALOS_PROFILE = 'test'
conda run -n PersonalOS python manage.py backfill_spot_klines --symbols BTCUSDT ETHUSDT BNBUSDT --start 2026-12-20 --end 2026-12-22 --workers 2
```

在正式版稳定标签代码中，可用同一命令选择 `PERSONALOS_PROFILE=local`、`--all --period 1m --workers 2` 开展全量补录。成功写入的日档会在下一次运行时校验并复用。`--refresh` 可重新下载日期范围。`binance-spot-klines-audit.json` 记录目标、已处理状态及缺失日期。进程可停止后继续运行，已写入日档不会丢失。

### 数据字段与核验

每个日档数据库行中有交易对、周期、UTC 日期、实际首末时间、根数、缺口区间、压缩数据、数据 SHA-256、来源 URL、来源摘要及核验时间。解压后是币安官方的 12 列 K 线数据，开收盘时间统一为毫秒，价格与成交量保留字符串精度。第 7 到 11 个字段为收盘时间、报价货币成交额、成交笔数、主动买入基础货币数量、主动买入报价货币数量。最后一个字段为原接口保留值。

- 下载的月度、日度 ZIP 在读取前核对官方 `.CHECKSUM`。2025 年及以后的币安现货 ZIP 微秒时间戳转换为毫秒，旧毫秒文件直接读取。
- 月档缺少的日期先尝试日档，再使用 REST 按时间分页补录。无数据日期明确记录为缺失，不生成 K 线。日档内没有数据的 UTC 区间保存在 `gaps` 字段，包含首日交易开始前的区间。
- 已关闭 UTC 日才写入档案。默认两个并行下载任务，REST 访问间隔有上限并按币安 429/418 退避。下载、解析和压缩会增加网络、CPU 和磁盘负载，逐交易对补录耗时可能很长。
- 2017 年等早期官方档案出现过 K 线开收盘时间不对齐的记录，2020-12-21 官方档案也存在收盘时间早于开盘时间的记录。保留官方时间，在 `candle_quality` 中逐日统计时间异常。月档个别日期失败时继续补录其余日期，再用日档、REST 核对。REST 确认整日无源数据时记录 `candle_absence`，报告单列来源缺口；档案校验失败且 REST 未能补齐时单列错误。下一次 `--refresh` 可重新核对。

### 全量分钟线持续维护

在对应环境目录中创建 `binance-spot-kline-maintenance.json`，用首次补录截止日期配置全量任务。例如：

```json
{"enabled": true, "initialEnd": "2026-12-22", "workers": 2}
```

启动本地实例后，维护进程从当前现货目录的各交易对最早 1 分钟 K 线开始补录，Windows 上采用较低进程优先级。`binance-spot-klines-audit.json` 记录初始全量范围与进度；`--resume` 可依据归档覆盖与同一范围报告继续处理尚未完成的交易对。首次补录结束后按 UTC 日续补，包括服务停机期间已闭合的日期。新增交易对也会重新检查初始历史。增量报告是 `binance-spot-klines-incremental-audit.json`，维护进度为 `binance-spot-minute-maintenance-state.json`，日志为 `binance-spot-klines-maintenance.log`。

配置的 `enabled` 改为 `false` 并重启相应实例即可暂停；重新启用可接着写入已有归档。剩余空间低于 20 GiB 库会停止新增归档。全量任务的完成情况以实际归档、报告中的源缺口及错误为准。

## 逐笔成交和连续盘口

独立的 `binance-spot-market.sqlite3` 保存原始成交及订单簿。REST、ZIP 和 WebSocket 均使用币安公开行情，无需密钥。

在本地实例的数据目录创建独立配置 `binance-spot-collector.json`：

```json
{"enabled": true, "symbols": ["BTCUSDT", "ETHUSDT", "BNBUSDT"], "depthLimit": 7500, "tradeHistoryDays": 1}
```

启动对应实例后即自动采集，无需在浏览器打开看盘页面。`depthLimit` 控制初始快照的每侧档数。`tradeHistoryDays` 表示首次逐笔成交日档补录的回溯天数；此后会从已记录的下一 UTC 日继续补录停机期间的成交，默认 1 天。实时盘口无法从普通公开接口获取既往连续变化，停机区间明确记录为分段。

可临时验收实时采集、导入指定日期的历史逐笔成交并查询归档状态：

```powershell
conda run -n PersonalOS python manage.py collect_spot_market --symbols BTCUSDT ETHUSDT BNBUSDT --seconds 60
conda run -n PersonalOS python manage.py backfill_spot_trades --symbols BTCUSDT --start 2017-08-17 --end 2017-08-18
conda run -n PersonalOS python manage.py audit_spot_archive --symbols BTCUSDT ETHUSDT BNBUSDT
```

`trades` 以交易对和成交 ID 去重，保存真实交易时间（微秒）、价格、数量、买方挂单方标记、数据来源。官方历史日档和 REST 可补齐成交额、最佳匹配字段；WebSocket 没有这些字段时留空。`trade_days` 记录完整 ZIP 来源摘要、实际笔数和成交 ID 缺口，`trade_gaps` 记录实时采集发现的缺口与修复状态。近期小缺口使用公开 `historicalTrades` 接口回补，较大缺口由对应日期的日档修复。

`book_segments` 记录每条连续订单簿序列的起始快照、更新 ID、时间和关闭原因。`book_updates` 保存每条 100ms 增量事件的真实更新 ID、交易所时间、接收时间与压缩的买卖价量变化。增量跳号时结束当前连续区间、重新获取快照。`finance_spot_market.replay_book(segment, before_us)` 可按顺序重建归档区间内的盘口。初始快照之外且从未更新过的更远价位没有数据。

初始盘口快照优先从币安 `data-api.binance.vision` 获取。该专用主机连接异常或返回服务端错误时，自动尝试币安 `api.binance.com` 的同一公开现货深度端点。收到 418/429 时按 Retry-After 等待，不改用其他主机。

数据只在各实例独立目录内归档。连续采集与填补日档时检查剩余磁盘空间，默认下限 20 GiB；已存数据不自动删除。可修改配置中的交易对、设置 `enabled=false` 并重启对应实例暂停持续采集。数据量随市场活跃度、档位变化及运行时长而变化。

官方文档 [币安现货公共数据](https://github.com/binance/binance-public-data) 与 [现货 REST 行情](https://developers.binance.com/docs/binance-spot-api-docs/rest-api/market-data-endpoints)。
