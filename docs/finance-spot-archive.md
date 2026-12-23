# 币安现货历史行情归档

## 历史 K 线

`binance-spot-candles.sqlite3` 位于每个实例的 `DATA_ROOT`。归档过程只使用币安官方公开现货数据，无需密钥。原有 `binance-candles.sqlite3` 及日线归档仍可使用。看盘历史分页在完整覆盖查询窗口时优先复用新增档案，缺少区间则使用原有在线查询。

结束日期不包含当天，日期全部按 UTC 解释。省略起始日期时，从币安查询出每个交易对最早的该周期 K 线，并遵循复用代码的已知换标时间。当前 `--all` 使用币安交易中现货目录，历史已退市代码不在本次目录范围内。手动补录时应明确周期和日期范围，避免意外下载全市场全历史分钟线。

```powershell
$env:PERSONALOS_PROFILE = 'test'
conda run -n PersonalOS python manage.py backfill_spot_klines --symbols BTCUSDT ETHUSDT BNBUSDT --start 2026-12-20 --end 2026-12-22 --workers 2
```

成功写入的日档会在下一次运行时校验并复用。`--refresh` 可重新下载指定日期范围。报告记录目标、已处理状态及缺失日期。进程可停止后继续运行，已写入日档不会丢失。

### 数据字段与核验

每个日档数据库行中有交易对、周期、UTC 日期、实际首末时间、根数、缺口区间、压缩数据、数据 SHA-256、来源 URL、来源摘要及核验时间。解压后是币安官方的 12 列 K 线数据，开收盘时间统一为毫秒，价格与成交量保留字符串精度。第 7 到 11 个字段为收盘时间、报价货币成交额、成交笔数、主动买入基础货币数量、主动买入报价货币数量。最后一个字段为原接口保留值。

- 下载的月度、日度 ZIP 在读取前核对官方 `.CHECKSUM`。2025 年及以后的币安现货 ZIP 微秒时间戳转换为毫秒，旧毫秒文件直接读取。
- 月档缺少的日期先尝试日档，再使用 REST 按时间分页补录。无数据日期明确记录为缺失，不生成 K 线。日档内没有数据的 UTC 区间保存在 `gaps` 字段，包含首日交易开始前的区间。
- 已关闭 UTC 日才写入档案。默认两个并行下载任务，REST 访问间隔有上限并按币安 429/418 退避。下载、解析和压缩会增加网络、CPU 和磁盘负载，逐交易对补录耗时可能很长。
- 2017 年等早期官方档案出现过 K 线开收盘时间不对齐的记录，2020-12-21 官方档案也存在收盘时间早于开盘时间的记录。保留官方时间，在 `candle_quality` 中逐日统计时间异常。月档个别日期失败时继续补录其余日期，再用日档、REST 核对。REST 确认整日无源数据时记录 `candle_absence`，报告单列来源缺口；档案校验失败且 REST 未能补齐时单列错误。下一次 `--refresh` 可重新核对。

### 长期日线与滚动分钟线

正式版的维护配置保存在实例自己的 `DATA_ROOT` 中：

```json
{"enabled": true, "minuteRetentionDays": 30, "workers": 8}
```

维护器分别保存两种数据：

- 当前交易中的全部现货交易对从首根日 K 起归档完整 12 列日线，并在每个 UTC 日后续补闭合日线。月线、年线按需从完整字段日线汇总，不另存重复周期数据。完整行可通过 `finance_spot_candles.full_window()` 读取；`derived_window()` 从日线生成完整字段月线或年线。
- 1 分钟线只保留最近 30 个已闭合 UTC 日期分区 `[UTC 今天 - 30 天, UTC 今天)`，每日自动补入新闭合日期并清理边界外的 `1m` 档案及其质量、来源缺口记录。当日未闭合分钟由实时行情读取，不进入闭合日归档。
- 秒级数据不做全市场预存。用户查看时按需读取 1 秒线；5、15、30 秒显示从 1 秒数据派生。`binance-candles.sqlite3` 的一秒窗口缓存采用 LRU，最多保留 256 个窗口，每个请求窗口不超过 900 根。
- 逐笔成交和盘口仍由独立 `binance-spot-market.sqlite3` 保存，现有 7 日滚动策略不变。

升级后旧版本遗留的全历史 1 分钟档案需要手动清一次。先暂停维护并停止使用该数据库的实例，再运行：

```powershell
$env:PERSONALOS_PROFILE = 'local'
conda run -n PersonalOS python manage.py prune_spot_klines --period 1m --keep-days 30 --compact
```

该命令只删除 cutoff 日期以前的 `1m` 分区、`1m` 质量记录和来源缺口，再截断 WAL 并执行 `VACUUM`。它不会删日线、逐笔成交或盘口。重启正式版后，配置的后台维护会补齐最近 30 天分钟线并继续日线全历史任务。K 线与成交归档在剩余空间低于 20 GiB 时停止新增数据。维护状态、两类报告和日志分别写入实例数据目录；所有补录可按已验证日档断点续跑。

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
