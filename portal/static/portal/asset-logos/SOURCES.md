# 市场标的图标

- 加密资产图标来自 [Cryptocurrency Icons](https://github.com/atomiclabs/cryptocurrency-icons/tree/1a63530be6e374711a8554f31b17e4cb92c25fa5) 的 32 像素彩色 PNG 和 [币安资产图标](https://bin.bnbstatic.com/static/assets/logos/BTC.png)。资产范围按币安现货目录核对。
- 股票和 ETF 图标来自 [LogoAPI 标志库](https://github.com/logoapi/logo-api/tree/609685cbe205c33b071ecb9190eda228e406bbaa) 和 [TradingView 证券图标](https://s3-symbol-logo.tradingview.com/spacex--big.svg)。核对证券代码、挂牌市场、币种和资产类别后建立映射。部分 ETF 使用发行方标志。
- 本次补入的部分美股图标从 [币安美股市场目录](https://www.binance.com/en/stocks-landing) 使用的官方静态资源缓存到本地；逐项核对当前证券全称、挂牌市场、币种和资产类别，并剔除已确认的占位图、旧代码图案及身份不明的共用图案。发行人和基金的图像仍属各自权利人，来源记录在目录映射中。
- 本批另从 TradingView 补入 56 个美股和 12 个港股图标；从固定到 2023-10-06 的 Nasdaq 标志数据快照逐条核对并采用 ACIC、JTAI、SDOT、SNDL 四个仍与当前发行人相符的图标。旧快照只作候选来源，不作为当前证券目录。
- SLB 图标缓存自 [LogoAPI 股票代码接口](https://logoapi.sh/docs/logo-by-stock-ticker)，本次接口返回公司字标（`wordmark`）；已与 [SLB 官方品牌介绍](https://www.slb.com/about/who-we-are/our-history/2020s)核对，并按 NYSE、USD 和当前证券全称绑定。
- CMBT、FLG、LUXE、AMCX 的 LogoAPI 结果来自带交易所限定的代码查询，接口返回公司站点 favicon；原始 SVG 已栅格化为本地 PNG，按上市信息与公司公告逐一核对后收录。映射保留上游返回类型、源文件摘要和发行方核验链接。
- AAMI、AIG、BACC、BRSL、CITR、GPGI、HACQ、NPKI、FRNM、ELVR、HTO、XRN、TXNM、PVLA、BRNX、SLSN 的缓存图来自 [Eulerpool Logo API](https://eulerpool.com/logo-api) 代码查询结果；逐项与 SEC、发行人官网或投资者关系资料核对标的身份和图案，转换为本地 PNG，保留上游和缓存图摘要。
- 港股 3329（BOCOM International）和 6160（BeOne Medicines）使用 [Ticker Logos CDN](https://www.allinvestview.com/tools/ticker-logos/) 的公司域名标志。按 HKEX 公告核对上市身份和图案，并在传统金融页显示服务要求的来源链接。
- COR、SEI、DCH 图标从 [Cencora 官网](https://www.cencora.com/)、[Solaris Energy Infrastructure 官网](https://www.solaris-energy.com/)和 [Dauch 官网](https://www.dauch.com/)的 favicon 资源缓存；分别按交易所代码、币种和当前全称核对，记录原始资源和缓存摘要。
- HYFT 使用 MindWalk 官网 FAVICON.png，按 MindWalk 投资者关系页核对 NASDAQ: HYFT；RJET 使用 Republic Airways 官网 Apple touch icon，按公司投资者 FAQ 核对 NASDAQ: RJET；XBOX 使用 Roundhill 官网 favicon，并按 Cboe BZX 上市页核对基金与代码。三项均直接缓存发行人 PNG，保留原图 SHA-256。
- ORKA、DFTX、LKFT、DMRA、MZTI、NHP、OPLN、JBTM 和 ELE 分别从其发行人官网缓存现行图标；其中 DFTX 使用官网 SVG，DMRA 的 ICO 转为本地 PNG，其余使用官网 PNG。分别以发行人 SEC 文件、投资者关系页或交易所资料核对当前名称与代码，记录原图与缓存摘要。
- SGI 从 Eulerpool Logo API 代码接口缓存；与 Somnigroup 官方投资者 FAQ 的纽约证券交易所代码及公司资料页的现行品牌图样核对后收录。
- 图标用于识别各自的币种、上市公司或基金发行方。品牌标志归各权利人所有。开源图标的许可和上游声明与图标一并保留。
- ASML、SK 海力士和伯克希尔·哈撒韦的 PNG 使用 Wikimedia Commons 的标志预览图，来源分别为 [ASML](https://commons.wikimedia.org/wiki/File:ASML_Holding_N.V._logo.svg)、[SK 海力士](https://commons.wikimedia.org/wiki/File:SK_Hynix.svg) 和 [伯克希尔·哈撒韦](https://commons.wikimedia.org/wiki/File:Berkshire.png)。
- company 图标来自 [LogoAPI 证券图标包](https://logoapi.sh/ticker/bundle/all.json)，按代码和发行人名称匹配美股目录，证券市场、币种和名称变动时不再沿用原映射。ETF 使用发行方标志，图标库许可证见同目录声明。
- 部分美股和港股 company 图标来自 [TradingView 证券图标](https://s3-symbol-logo.tradingview.com/hsbc--big.svg)，按交易所代码、币种、证券类别和名称核对后收录，逐条来源和发行人全称保留在映射文件。
- 新增部分美股和港股图标时，分别核对 TradingView 及 Yahoo Finance 的交易所代码、币种、证券类型和英文名称，交叉核对链接记录在映射文件中。

- UHAL 与 UHAL.B 共用 SEC 2026 年 Form 10-Q 第 1 页嵌入的 U-Haul Holding Company 标志原图；公司投资者 FAQ 核实 NYSE: UHAL 和 UHAL.B。原始 JPEG SHA-256：CAF33434599C87C7A1500C6BBE755B05674E24DC0A30C0364182120A205EC31F。
- 港股 01020 使用香港交易所公告《Change of Company Name, Stock Short Name, Company Logo and Company Website》第 2 页的 CIPRUN TECH 新标志；公告核实代码 01020 与新公司名称。页面矢量标志按原比例栅格化为本地 PNG，SHA-256：41B3065F7CF0F68859605B2570F6764CEAB08DB4B66B9FD874AE3B49A7C6FE7B。

- VYLR 使用 Vylor 2026 年第三季度官方业绩公告内的公司字标，并以 SEC 2026 年 Form 10-Q 核实 Vylor Inc. 与 NYSE: VYLR；本地 PNG 保留公告中的透明背景及原图 SHA-256。
- MSGR 使用 MSG Rangers 官方 2026 年第一季度业绩公告内的 Rangers／MSG Rangers 字标，并以公司投资者关系页核实 NYSE: MSGR；本地 JPEG 保留公告原图及 SHA-256。
