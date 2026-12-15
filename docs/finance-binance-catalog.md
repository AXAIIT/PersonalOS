# 币安传统金融对账口径

## v0.2.9 美股剩余缺口复核

复查 v0.2.8 留待核验的 208 个美股代码。范围仍为同一份 2026-12-15 币安简体中文传统金融现货公开目录，并非一份新的中国大陆账户交易快照。对照美国交易所名单、发行人 SEC 备案中的证券类型及原市场公司行动：

- 补录 62 个已确认身份的美国挂牌股票。政府备案明确为普通股的 BDC 或 REIT 发行人股票可收录，作为封闭式基金挂牌的份额、信托受益份额、合伙单位和优先股存托份额不归作普通股。不同交易所同一股票只录已核对的美国主记录。
- 119 个不纳入当前普通股目录。包括并购后已停止交易的旧代码、现有停牌、已注销的股份和非普通股的产品。不把停牌写成正式退市，也不把并购继任者、合股或代码变更当成旧行情别名。比如 [MLEC](https://www.sec.gov/Archives/edgar/data/1354457/000135445726001195/mlecdelistreason.txt) 已停牌，正式移除另有生效日。
- 27 个保留待核：它们有场外标识或记录，但未验证币安是否仍提供对应证券的有效现货交易。不得单凭 OTC 或公司进入重组就声称股权已注销。
- [AVRX](https://www.nasdaqtrader.com/TraderNews.aspx?id=eca2026-933) 用合并后新挂牌的股票身份，不继承 NXTC 的旧日线；[DXR](https://www.sec.gov/files/rules/icdereg/2026/ic-36416.pdf) 以 SEC 已终止其投资公司注册及[发行人的 Nasdaq 普通股备案](https://www.sec.gov/Archives/edgar/data/27367/000149315226054918/form8-k.htm)为准，不沿用旧的封闭式基金标签。
- 新的美股文件显示 4,674 个股票、3,083 个 ETF；港股仍为股票 915、ETF 100。只需替换本机美股目录 JSON，既有价格档案、自选及港股文件不动。GitHub 不附数据文件；本版不增加行情数据源、不部署。

## v0.2.8 美股补录

以 2026-12-15 14:28–14:32 UTC 逐页捕获的币安简体中文公开股票与 ETF 分类为基线：4,831 个股票栏代码、3,132 个 ETF 栏代码。与旧本机快照的缺口为 444 个股票栏代码、50 个 ETF 栏代码。使用 [Nasdaq Trader 原市场名录](https://www.nasdaqtrader.com/Trader.aspx?id=SymbolDirDefs)、发行人和 SEC 的公司行动资料复核：

| 缺口处理 | 股票栏 | ETF 栏 |
| --- | ---: | ---: |
| 补录 | 225 | 1 |
| 暂不收录 | 11 | 49 |
| 待核 | 208 | 0 |

- 在已核对普通股与普通股存托凭证中纳入 197 个原先仅因 Nasdaq 财务状态 D/E/H 没有显示的代码。D/E/H 是持续上市条件或申报提示，不等于停牌或退市；仍以交易所具体公告为准。已停牌或并购退出的旧代码不补入。
- 补入 [21Shares Bitcoin ETF（TBIT）](https://www.sec.gov/Archives/edgar/data/1869699/000121390026129288/ea0315308-8k_21shares.htm)，同一基金原代码为 ARKB，不重复加入；其余缺口是 46 个已公告清盘或停止交易的 ETF 和 3 个 ETN。
- BZ（NASDAQ，看准科技存托凭证）和 CL（NYSE，高露洁普通股）按各自证券身份显示。原油沿用原档案键和旧入口，不把历史、报价或收藏串到股票上。这两个新增证券暂无同身份行情接入。
- 安装新版美股 JSON 后显示 4,612 个美股股票、3,083 个美国 ETF；港股 915 个股票栏、100 个 ETF 栏不变。仅替换数据根目录下的 `finance_binance_us_roster.json`，保留 `finance_binance_hk_roster.json` 和其他数据、档案。未换文件则维持旧目录。回退至旧程序时可用原快照恢复原目录；旧程序不会识别新增的同代码股票身份。
- 补录范围只是此前公开目录的缺口，不表示旧入库标的已全量重审，也不代表中国大陆账号下单资格。程序不自动下载或分发快照；数据不提交 Git，也不随 GitHub Release。

## v0.2.6 简体中文公开目录复核

2026-12-15 14:18 UTC，在同一匿名浏览环境切换简中与英文页面比对；语言路径 `zh-CN` 不代表用户位于中国大陆，也不代表账户地区。

- [港股股票](https://www.binance.com/zh-CN/markets/tradfi-HK-Stocks)逐页 915 条，[港股 ETF](https://www.binance.com/zh-CN/markets/tradfi-HK-ETFs)逐页 100 条。1,015 组代码和分类与上一版英文公开目录完全一致，无增减。
- [美股股票](https://www.binance.com/zh-CN/markets/tradfi-US-Stocks)和[美股 ETF](https://www.binance.com/zh-CN/markets/tradfi-US-ETFs)从首末页和页数推算分别 4,831、3,132 条；首末页代码抽查与英文页面一致。没有逐条重读美股，不能把这两个数视为唯一标的或当前真实可交易数。PersonalOS 美股经身份审核的快照仍是 4,387 股票、3,082 ETF。
- 未找到由币安公开提供的中国大陆直接股票/ETF 专属目录。可浏览、可见报价和可下单是不同的；[美股条款](https://www.binance.com/en/about-legal/terms-securities-trading)和[港股条款](https://www.binance.com/en/about-legal/terms-securities-trading-hk)均说明交易可能受地区限制。不能从语言、匿名页或价格空值推断个人账户资格。

v0.2.6 无需重下或替换 v0.2.5 的目录 JSON。原证券详情、收藏和行情接入未改；新的「市场」空页不加载现货或传统金融目录。


## 目录展示与行情是两件事

v0.2.0 起，股票与 ETF 只有在币安直接股票产品的公告或其他明确的官方证据中出现，并能与原市场证券身份对应，才进入传统金融目录。港交所和 Nasdaq Trader 的证券目录只能证明哪一种证券在原市场上市，不能证明币安提供这只证券。币安 bStocks 和 USDⓈ-M 永续作为另一类产品保留，不用它们的上架证据替代直股准入，也不用其报价补直股 K 线。

- 原市场身份至少核对市场、代码（含股类）和币种，ETF 另核对品类。不确定的只记为待核。普通看盘目录不需要币安 API Key，不会用个人账户权益自动增删标的。
- 已核验的上架公告只能证明公布范围，不能证明此刻仍可交易，更不能证明名单穷尽。公开快照不会冒充实时可交易名单。
- 完成准入不代表本地历史完整。行情仍由原市场来源提供：现有 Alpaca Basic 配置用于美国 IEX 上笔成交和符合权限的 SIP 已完成日线，港股目录证据本身不提供行情。未接入或无数据就不显示为实时；不扩展在线小时线、分钟线。

## v0.2.3 交易参数离线核对

[币安美股](https://www.binance.com/en/trade-parameters?biz=stocks)与[币安港股](https://www.binance.com/en/trade-parameters?biz=hkstocks)的公开交易参数页只说明页面收录，**不提供实时买卖状态或分地区、账户权限**。两份表均已逐页核对。2026-12-15 的结果：

| 市场 | 币安表行数 | 严格匹配 | 待核或排除 |
| --- | ---: | --- | ---: |
| 美国 | 7,964（399 页） | 4,387 只股票、3,082 只 ETF | 495 |
| 香港 | 1,013（51 页） | 903 只股票、75 只 ETF、32 个其他直接证券 | 3 |

美国使用 Nasdaq Trader 的同日参考表逐项核对主上市地和类别。待核包括缺少明确身份或类型、Nasdaq 财务状态非正常值、旧档案冲突及非同形代码；不将这些情况描述成币安下架。香港的三项排除、其他证券分类及五位柜台规则见[港股目录说明](./finance-binance-hk-roster.md)。不使用合约、代币或原市场报价补作币安交易资格。

**只发布程序，不再分发整份数据。** [港交所使用条款](https://www.hkex.com.hk/global/exchange/terms-of-use?sc_lang=en)限制数据和派生目录的再分发；在没有明确数据使用许可前，原表、核对后的逐条清单均不写入 GitHub，不随 Release 或同步传输。程序不代抓这些页面，也不自动获取行情。未配置任何本机快照时，仍显示原有 564 个可核对条目。快照须从你有权加工、保存并在本机显示的来源生成，不要把仅能查看的数据或含密钥的文件放入仓库。

为测试版安装已授权快照：

1. 参照[港股格式与指令](./finance-binance-hk-roster.md)。美股输入是官方 US Stocks 参数表每行一个原始代码（保留顺序和重复行）、对应时间的 Nasdaq Trader 两份名单和核对时间。以下的总行数与时间是示例，替换成你的快照实际值。
2. 输出保存在测试版数据目录（如另设 `PERSONALOS_DATA_ROOT`，改成其 `test` 子目录），审阅终端返回的匹配/待核统计。快照结构检查不能代替来源授权或确认交易权限。
3. 从同一个 PowerShell 窗口启用并重启。仅限 `test` / `local` 本机配置，不在同步站加载。两份可独立启用，未加载一侧保留旧目录。

```powershell
$target = Join-Path $env:LOCALAPPDATA 'PersonalOS\data\test'
New-Item -ItemType Directory -Force $target | Out-Null
conda run -n PersonalOS --no-capture-output python -m scripts.reconcile_binance_us_parameters --binance-codes .\us-codes.txt --nasdaq .\nasdaqlisted.txt --other .\otherlisted.txt --archive .\portal\finance_tradfi_instruments.json --prior-evidence .\portal\finance_binance_direct_evidence.json --captured-at 2026-12-15T12:19:00Z --expected-rows 7964 --output (Join-Path $target 'finance_binance_us_roster.json')
$env:PERSONALOS_TRADFI_AUTHORIZED_SNAPSHOTS = '1'
.\启动测试版.cmd
```

打开 `http://127.0.0.1:8781/finance/?market=tradfi`。浏览器没有实时报价时仍照常显示暂无数据；本次未改变原市场行情规则，不新增港股在线报价，也不自动放开新美股的在线行情。

## v0.2.1 展示范围

- 加密现货通过币安官方免密钥行情接口读取交易中的 Spot 交易对，默认计价币为「全部」，仍可手动筛 USDT 等。不把停牌、纯杠杆或期货交易对当作现货。若股票代币确实在币安现货市场交易，按它的现货代码展示，不替代直股。
- 传统金融仅展示已核对的直股和 ETF，去掉 9 个不能在币安作为现货买卖的商品与外汇参考项；原历史档案与旧详情链接保留。币安美国直股全量接口需授权，只能确认美国端；港股另需可核对的官方清单。目前 564 个仍是可验证的目录子集，不是当下全量。

## v0.2.0 已核对的范围

- [可机读直股证据](../portal/finance_binance_direct_evidence.json)保存每个标的的币安原代码、市场身份、引用的证据时间和来源链接。股票与 ETF 共 564 个：美股 466 只、美国 ETF 94 只、港股 2 只、香港 ETF 2 只。另保留 9 个商品与外汇参考项。
- 在原始注册表补入 228 个逐一验证的股票与 ETF；113 个旧股票/ETF 没有达到本版证据门槛，从普通列表、自选筛选和目录接口隐藏，不删除历史档案或旧详情链接。美股包括经 [9 月 10 日](https://www.binance.com/en/support/announcement/detail/58fc95e4414949e98e2755457d740261)、[9 月 17 日](https://www.binance.com/en/support/announcement/detail/fc27940513794d51ae30024abdc4daae)与 [12 月 10 日 ADR 通知](https://www.binance.com/en/square/post/397279753164539)核实的记录。港股/ETF 四个具体代码来自[币安研究明确列举](https://www.binance.com/zh-TC/research/projects/hk-stocks-and-multi-asset-diversification)，另核对原市场身份。
- STX 有单独的 Binance Stocks 证据，所以它不是靠 bStock STXB 准入的。CL 在 PersonalOS 已代表 WTI 原油，跟币安公告里的 Colgate-Palmolive 不是同一个标的；暂不收录股票 CL，避免覆盖原油历史。

## v0.1.98 历史对账记录

2026-12-15 核对：应用中的原股/ETF 240 → 449（新增美股 151、美国 ETF 55、港股 1、香港 ETF 2；其中 STX 是另经 Nasdaq 验证的 bStock 原标的，不计入 205 只美股直股公告缺口）；含商品、外汇和未上市参考项的目录总数 252 → 461。

- 美股：按 [9 月 21 日公告](https://www.binance.com/en/square/post/368979201431387)、[12 月 3 日公告](https://www.binance.com/en/support/announcement/detail/986b1f7331e34da19c4e84eac2fe569f) 和 [Nasdaq Trader 交易所名录字段](https://www.nasdaqtrader.com/Trader.aspx?id=SymbolDirDefs)，核对公告所列 229 个代码，24 个已在原目录。比对的是公布范围，不是当前可交易状态。
- 香港：参考 [币安港股发布说明](https://www.binance.com/en/support/announcement/detail/bacc7186b9bf46889f081561d8d7ff22)、[币安研究列举的明确代码](https://www.binance.com/zh-TC/research/projects/hk-stocks-and-multi-asset-diversification) 及港交所/发行人资料，新增 0939、2800、3033。不是香港全部证券，也不是币安全部港股。
- bStocks 与 USDⓈ-M 永续分开。例：ZHONGJIB 是指向 3308.HK 的代币，并不是深市 300308.A 股。不要由代币或合约报价补原股日线。28 份币安公开准入公告中的 125 个代币底层 ISIN 另列在[代币准入交叉引用](../portal/finance_binance_bstocks_admission.json)，这不是现货当前可交易清单。每条已新增标的的依据及原名录文件哈希见 [可机读对账清单](../portal/finance_catalog_provenance.json)。

## 不用币安 Key 核对美国证券身份

用 Nasdaq Trader 的公开目录做只读核对；这不会改变条目准入，也不需要币安认证：

```powershell
conda run -n PersonalOS --no-capture-output python -s manage.py audit_binance_tradfi --fetch nasdaq other | Out-File -Encoding utf8 .\us-listing-reference.json
```

离线可以改用 `--nasdaq-file` 和 `--other-file`。持有旧币安名单时也可用带时区的 `--as-of` 指定核对时点，避免将尚未生效或已下架的记录误当成当时可买。香港身份参考[港交所证券列表](https://www.hkex.com.hk/services/trading/securities/securities-lists?sc_lang=en)，仅匹配对应的证券/币种，不把双柜台合并成一个可交易代码。

## 读当前直股名单

[Binance Stocks Exchange Info](https://developers.binance.com/en/docs/catalog/advanced-trading-stocks-trading/api/rest-api/market-data) 当前公开文档描述 **美股**，只读请求需要 API Key header，不需 API Secret，不代表香港名单或证券类别。在有资格访问币安的环境里，使用该账户的只读密钥；不要发到聊天或提交到仓库。

```powershell
$env:BINANCE_STOCKS_CATALOG_KEY = Read-Host 'Binance Stocks 只读 API Key' -MaskInput
conda run -n PersonalOS --no-capture-output python -s manage.py audit_binance_tradfi --fetch stocks nasdaq other | Out-File -Encoding utf8 .\stocks-catalog-audit.json
Remove-Item Env:BINANCE_STOCKS_CATALOG_KEY
```

如果已有保存的官方名单，可完全离线使用 `--stocks-file`、`--nasdaq-file`、`--other-file`。bStocks 和期货分别使用 `--tokenized-file`、`--futures-file`（或者显式 `--fetch tokenized`、`--fetch futures`）。每份名单单列，记录哈希；账号权限、HTTP 451 或目录无法匹配时会报错或列为待核，不会自动删目录、生成走势图或重试其他站点。

实现参考 [币安官方独立 Stocks SDK](https://github.com/binance/binance-connector-python/tree/master/clients/stocks) 与 [CCXT 的独立 Stocks 类型](https://github.com/ccxt/ccxt/blob/v4.5.97/ts/src/binance.ts#L3424-L3483)。本地命令直接访问已文档化的只读接口，没有下单权限或签名流程。
