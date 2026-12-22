# 传统金融原图：一键安装与覆盖审计

这里只核对「金融 → 币安 → 传统金融」里的美股股票、美股 ETF、港股股票、港股 ETF。不是交易权限，不改行情来源或标的目录。

## 一键安装三个已核实的原图

在仓库根目录运行：

```powershell
git fetch --tags
.\启动PersonalOS.cmd -Revision v0.2.11
```

保留启动窗口，再开一个 PowerShell，在仓库根目录运行：

```powershell
$env:PERSONALOS_PROFILE = 'local'
$commit = git rev-parse 'v0.2.11^{commit}'
Set-Location (Join-Path (Get-Location) "data\PersonalOS\releases\$commit")
conda run --no-capture-output -n PersonalOS python manage.py import_tradfi_logos --reviewed
conda run --no-capture-output -n PersonalOS python manage.py audit_tradfi_logos
```

- `MRK`：直接从[默沙东媒体库](https://www.merck.com/media/media-library/)下载原 PNG，按媒体库要求保留原字节与版权声明。[`MRK` 是该公司在纽交所的代码](https://www.merck.com/media/company-fact-sheet/)；不是德国 Merck KGaA。只限本机登录后的个人非商用看盘。
- `FIG`：提取 [Figma 官方品牌包](https://www.figma.com/using-the-figma-brand/)中的全彩 SVG，不改图，保留四周空间；仅用于识别 [纽交所 FIG](https://www.sec.gov/Archives/edgar/data/1579878/000162828026070272/fig-20260930.htm)，不表示合作。
- `0700`：继续使用[腾讯官方媒体库](https://www.tencent.com/newsroom/media-resources/logos/)原图。已导入则跳过；如果官方站拦住命令行下载，可以在浏览器下载，再用[离线方式](finance-local-completion.md#原图先从腾讯控股-0700-开始)导入。某条失败不回滚已经成功的其他项，也不会覆盖旧图。只装默沙东可在 `--reviewed` 后加 `--symbol MRK`。
- 不需要 API Key、不热链、不在签入文件或 Release 上传原图。刷新[传统金融](http://127.0.0.1:8780/finance/?market=tradfi)后分别搜索 `MRK`、`FIG`、`0700`；其他未核验图标不会用占位图冒充。

导出当前本机缺口（可用 Excel 打开 TSV）：

```powershell
conda run --no-capture-output -n PersonalOS python manage.py audit_tradfi_logos --format tsv > (Join-Path $env:USERPROFILE 'Downloads\PersonalOS-传统金融图标缺口.tsv')
```

审计按当前实例实际加载的目录计数，仅把匹配市场、币种、类别且通过原字节校验的图计为已核验；缺文件、无效图、重复原字节单列。旧版离线导入命令保留；新导入如果把同一图片字节登记到不同标的，会拒绝写入。不同编码不等于不同图，仍要逐只核对基金的真正标志。

## 数据源核对

- [币安传统金融目录](https://www.binance.com/zh-CN/markets/tradfi-US-ETFs)提供候选，但抽查美股 ETF 首屏 30 个标的只有 16 个不同图片地址，其中 12 个共用一张；[通用条款第 27 条](https://bin.bnbstatic.com/static/cms/cg08ou2ak0tn7mcplvfg/file/47a848de135d5747a84c1f66307920fe3d23eca2f500accc64e136f1499ba387.pdf#page=47)不是第三方本机缓存或分发这些商标的授权。
- [Nasdaq Data Link LOGO](https://data.nasdaq.com/databases/LOGO)有可测试的证券级目录，但部分样本不代表整体覆盖；没有启用账户、付费订阅或取得具体本机使用授权。其他供应商的缺省图片或基金管理方标识不能当成逐只 ETF 原图。
- 装入两份当期目录快照和上述三个原图的独立云端验收：美股股票 2/4674、美股 ETF 0/3083、港股股票 1/915、港股 ETF 0/100。合计 3/8772。这不是对你电脑实际覆盖的断言。
