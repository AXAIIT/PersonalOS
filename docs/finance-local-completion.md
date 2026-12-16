# 传统金融：本机原图与日线补档

本功能用于私有回环实例中的管理员。目录、图标和历史覆盖分别核验；目录有股票代码，不代表有可用图标或行情。本版不用换 `finance_binance_us_roster.json` 或 `finance_binance_hk_roster.json`。

## 从正式版的代码运行维护命令

在仓库目录启动指定版本（开着运行窗口），再用另一个 PowerShell（仓库目录）执行维护。以下设置应用到当前窗口；如有自定义 `PERSONALOS_DATA_ROOT`，使用启动时相同的值。

```powershell
git fetch --tags
.\启动PersonalOS.cmd -Revision v0.2.13
```

```powershell
$env:PERSONALOS_PROFILE = 'local'
$commit = git rev-parse 'v0.2.13^{commit}'
Set-Location (Join-Path "$env:LOCALAPPDATA\PersonalOS\releases" $commit)
```

如果你是直接从已解压的发行包启动，则进入该发行包根目录。以下使用既有 Conda 环境 PersonalOS。密钥由你本机已有的环境变量提供，不写本项目或聊天。

## 原图：先从腾讯控股 0700 开始

[腾讯官网素材库](https://www.tencent.com/newsroom/media-resources/logos/)提供个人或编辑用途的原图；保持原字节，不为圆形容器裁去标志主体。打开官网的 **Tencent Blue Logo**（竖式蓝标），或直接[下载官方 PNG](https://www.tencent.com/wp-content/uploads/2022/12/02_Tencent_Vertical-logo.png)，保存为 `tradfi-0700-original.png`。这是发行人的个人用途素材，不随 PersonalOS 源码、Release 或同步分发。

例如保存到下载目录，执行：

```powershell
conda run --no-capture-output -n PersonalOS python manage.py import_tradfi_logos --manifest .\docs\finance-logo-0700-approved.json --source-dir (Join-Path $env:USERPROFILE 'Downloads')
```

工具只读你已下载的审核原图，校验精确代码/交易所/币种、来源、实际字节类型和 SHA-256；它不会覆盖其他已核准原图。若下载地址返回网页或发行人换图，校验会拒绝，不会错图冒用。原图保存在所选配置的 `tradfi-official-logos` 目录；登录本机管理员后刷新传统金融 → 港股 → 股票，搜索 0700。未核准的标的保留占位：有些币安 ETF 行共用别的股票图片，不能当基金原图。不假定能公开下载就代表可用。参见[原图规则](./finance-original-logos.md)。

## 复用已经保存的原市场行情档案

- 当前实例已有的 `tradfi-original.sqlite3` 继续优先。对于缺少的标的或周期，登录本机管理员后，可以直接读项目 `PersonalOS/data/tradfi-original.sqlite3`，其次是 `%LOCALAPPDATA%/PersonalOS/data/tradfi-original.sqlite3`。只把你有权在本机复用的原市场档案放在共享根目录。只读访问、不搬动文件；没有旧档案就不会凭空生成。
- 如果旧档案只在正式版的 `data/local`，无需复制。要在同一个 PowerShell 窗口启动的开发副本临时读取它，可先运行 `$env:PERSONALOS_TRADFI_REUSE_FORMAL_ARCHIVE = '1'`，再运行 `.\启动测试版.cmd`。不同周期可各自使用单一来源，但同一周期不拼接不同档案；只有档案已有的分钟或小时线才会显示。
- 只给非同步的回环管理员会话提供跨实例档案读取。可选供应商补档数据库、配置和密钥仍留在各自实例；旧版同代码但不属于同一证券的行情不会挪用。

## 日线：只存核验过的独立历史序列

先跑预演，不请求行情、不改任何行情文件：

```powershell
conda run --no-capture-output -n PersonalOS python manage.py backfill_tradfi_history --identity-floors .\docs\finance-history-verified-floors.json --symbols AAP AAPL QQQ SPY 0700 2800 --bars 600
```

确认已有 Alpaca 密钥和套餐允许**本机保留数据**之后，可先补美股样本（因为需求不同，示例保留 7 天；实际不得长于允许期限）：

```powershell
conda run --no-capture-output -n PersonalOS python manage.py backfill_tradfi_history --region us --identity-floors .\docs\finance-history-verified-floors.json --symbols AAP AAPL QQQ SPY --bars 600 --apply --confirm-local-storage --retain-days 7
```

- 美股用 [Alpaca SIP 历史](https://docs.alpaca.markets/us/docs/about-market-data-api)，不拿 IEX 报价、币安代币或合约补成交日线。连接和可取数据仍以本机账号响应为准。
- 港股按 [Twelve Data EOD 说明](https://support.twelvedata.com/en/articles/12682324-end-of-day-eod-pricing-market-data)，港交所相关数据需要单独许可或可能不提供。只有你的提供方明确支持 XHKG 港币股票/ETF 日线且授权本机保存，才把上述参数换为 `--region hk --symbols 0700 2800` 执行；普通密钥或升级 Pro 不保证可用。
- 每批按已核验证券身份选择标的，请求限额可设 `--limit`（1–50）。每个标的最多 1,000 根，且不早于已核查的证券身份起点，不是从上市起的全量承诺。示例日期文件可追加逐项核对的证据，须和你实际目录中的名称及交易所一致。没有证据、没有权限、来源返回不匹配或无数据都不填。代码变动不自动串用旧标的历史。
- 原有 1 日档案优先且不被改写；新结果写进当前配置独立的 `tradfi-daily-supplement.sqlite3`。管理员可以继续在正常看盘页查看日线、历史分页、周/月/季聚合，不增加分时、实时。试运行量小时不会吞掉旧档案。
- 数据到期不再展示，可执行 `manage.py backfill_tradfi_history --purge-expired --apply` 清理过期补充项。授权结束应停止使用并按许可清理本地数据，不把 SQLite 文件和凭据带进 Git、同步站或对外分享。
