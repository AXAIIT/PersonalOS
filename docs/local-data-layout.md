# PersonalOS 本地数据与缓存布局

PersonalOS 的运行数据统一放在项目内 `data/PersonalOS/`。该目录加入 `.gitignore`，不会进入 Git 提交或 GitHub Release。

```text
data/PersonalOS/
├── data/
│   ├── local/          # 正式本机实例数据库、历史行情、附件和本机图片
│   ├── test/           # 开发副本独立数据
│   ├── peer-local/     # 本地同步演练环境
│   ├── peer-test/      # 测试同步站
│   ├── finance_*       # 本机共享市场目录快照
│   └── tradfi-original.sqlite3  # 可选的共享原市场历史档案
├── releases/           # 正式版稳定标签的代码副本
├── runtimes/           # 开发版依赖虚拟环境
├── backups/            # 开发数据刷新前的回滚备份
├── market-reference/   # 原始市场数据及核对资料
├── papernotes-audit/   # 论文补录审计日志
├── checkouts/          # 本机维护用检出副本
└── tools/              # PersonalOS 本机工具
```

## 迁移

从 `%LOCALAPPDATA%\PersonalOS` 搬来的资料先完整复制到上述目录。每个环境第一次通过仓库启动器启动时，启动器先安全停止同一环境的旧服务，再用 Robocopy 同步该环境目录中最后的改动，成功后记录一次性迁移标记，再启动新代码。这样可以捕获初始复制后、旧实例关闭前发生的数据库和附件变化。若同步失败，启动会中止，原数据保持不动。

旧的 `%LOCALAPPDATA%\PersonalOS` 副本会保留作回滚依据。确认本机所有环境都已从项目内目录正常启动并通过数据核对后，再自行删除旧副本；迁移不自动删除它。

API 凭据继续留在 Windows 凭据管理器，不会复制到项目文件。项目数据目录本身仍按 `.gitignore` 排除，避免上传本机数据库、附件、历史数据及配置。

## 历史数据与缓存

- 币安 K 线保存在每个 profile 的 `binance-candles.sqlite3`。页面优先读取本地归档，缺少区间时再从来源读取并保存，所以迁移数据根目录不会清空本机 K 线档案。
- 币安现货完整 K 线归档 `binance-spot-candles.sqlite3` 和原始成交、盘口归档 `binance-spot-market.sqlite3` 也位于各 profile，均属于本地行情数据。可独立配置后台持续采集，归档、日志和配置不进入代码发布与资料同步。
- 原市场股票/ETF 历史保存在各 profile 的 `tradfi-original.sqlite3`；可选共享档案放在 `data/PersonalOS/data/tradfi-original.sqlite3`。来源、交易所时段或复权口径无法核实时，不会跨源拼接。
- 行情列表、报价、目录、图表接口使用有 TTL 和容量限制的进程内缓存。它们重启后重建；实时报价不写成历史档案，避免把过期报价当成当前行情。
- 证券目录快照和本机批准的图片保存在共享目录或对应 profile 下，不在页面请求时反复下载源文件。

迁移后的本地图片可用 `manage.py audit_tradfi_logos` 核对，论文数据库完整性可用 `manage.py audit_papernotes_guides --integrity` 核对。日线历史由行情页优先从本地 SQLite 读取；`backfill_finance_daily` 会下载并写入数据，不是审计命令。
