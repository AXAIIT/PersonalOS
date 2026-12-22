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

官方文档 [币安现货公共数据](https://github.com/binance/binance-public-data) 与 [现货 REST 行情](https://developers.binance.com/docs/binance-spot-api-docs/rest-api/market-data-endpoints)。
