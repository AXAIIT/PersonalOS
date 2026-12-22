# 传统金融原始图标

传统金融不会用山寨图标、平台代币图标、ETF 管理公司通用图标或手绘近似图标代替证券原图。与币安清单对账时，先核实原证券代码、交易所、币种和资产类别。比如 Binance bStocks 的 `AAPLB` 是另一标的，币安对该代币公开了图标，也不等于获得 `AAPL` 原股图标的使用授权。

`portal/finance_logo_candidates.json` 是来源核查记录，不是运行时素材列表。官方原图来源已核实不等于允许打包或显示。候选 `005930`、`009150`、`AAPL`、`NVDA`、`QQQ` 的证据和相关条款在清单内，未把它们默认放进可用素材。v0.2.12 起恢复已有旧图标作为显示兜底，悬停标注为旧映射，不计入已核验覆盖。没有准确旧映射且没有已核验原图的标的仍使用占位。

`python scripts/import_tradfi_logos.py` 本地审核清单并打印没有已批准原图的标的，不联网。维护者获得可验证、适用于目标使用范围的授权后，再将经过人工复核的精确标的写入 `portal/finance_official_logos.json`，在 `rightsUrl` 记录适用证据，随后运行 `python scripts/import_tradfi_logos.py --stage <独立暂存目录>`。不要把私下书面授权或密钥写进公开索引。工具仅下载已审查的 HTTPS 源，拒绝跳转、变更后的哈希、非安全图像和候选文件；不会修改标的清单、运行时映射、源内容或原有文件。发布之前应检查权利、图标清晰度和 SHA-256。

## 在个人实例显示已经获准使用的原图

从 v0.2.10 起，`manage.py import_tradfi_logos` 可以对照运行时已加载的本机目录离线安装，校验原字节与审批记录，并保留已批准的其他标的。腾讯 0700 入门见[本机原图和历史补档](./finance-local-completion.md#原图先从腾讯控股-0700-开始)，不涉及 GitHub 发布图像。

只在你实际持有相应许可时创建 `approved-logos.json`，按子脚本的审核字段填写，并记录单独的 `rightsUrl`。只要许可证仍待核，就不要把候选复制到审核清单。测试配置可在同一 PowerShell 7 窗口运行：

```powershell
$logoDir = Join-Path (Get-Location) 'data\PersonalOS\data\test\tradfi-official-logos'
conda run -n PersonalOS --no-capture-output python -s scripts/import_tradfi_logos.py --manifest .\approved-logos.json --stage $logoDir
if ($LASTEXITCODE -eq 0) { Copy-Item .\approved-logos.json (Join-Path $logoDir 'approved.json') }
```

正式本机配置在 `data\local\tradfi-official-logos`；如果用自定义数据根目录，选择对应配置子目录。网页仅在本机管理员登录后读取，且校验原始图片哈希；不会实时调用发行方 CDN，也不会通过同步站或匿名浏览分发。不要把本机图标目录或授权材料提交到 Git。
