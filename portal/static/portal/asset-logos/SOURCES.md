# 市场标的图标

- 加密资产图标来自 [Cryptocurrency Icons](https://github.com/atomiclabs/cryptocurrency-icons/tree/1a63530be6e374711a8554f31b17e4cb92c25fa5) 的 32 像素彩色 PNG 和 [币安资产图标](https://bin.bnbstatic.com/static/assets/logos/BTC.png)。资产范围按币安现货目录核对。
- 股票和 ETF 图标来自 [LogoAPI 标志库](https://github.com/logoapi/logo-api/tree/609685cbe205c33b071ecb9190eda228e406bbaa) 和 [TradingView 证券图标](https://s3-symbol-logo.tradingview.com/spacex--big.svg)。核对证券代码、挂牌市场、币种和资产类别后建立映射。部分 ETF 使用发行方标志。
- 本次补入的部分美股图标从 [币安美股市场目录](https://www.binance.com/en/stocks-landing) 使用的官方静态资源缓存到本地；逐项核对当前证券全称、挂牌市场、币种和资产类别，并剔除已确认的占位图、旧代码图案及身份不明的共用图案。发行人和基金的图像仍属各自权利人，来源记录在目录映射中。
- 本批另从 TradingView 补入 56 个美股和 12 个港股图标；从固定到 2023-10-06 的 Nasdaq 标志数据快照逐条核对并采用 ACIC、JTAI、SDOT、SNDL 四个仍与当前发行人相符的图标。旧快照只作候选来源，不作为当前证券目录。
- SLB 图标缓存自 [LogoAPI 股票代码接口](https://logoapi.sh/docs/logo-by-stock-ticker)，本次接口返回公司字标（`wordmark`）；已与 [SLB 官方品牌介绍](https://www.slb.com/about/who-we-are/our-history/2020s)核对，并按 NYSE、USD 和当前证券全称绑定。
- CMBT、FLG、LUXE、AMCX 的 LogoAPI 结果来自带交易所限定的代码查询，接口返回公司站点 favicon；原始 SVG 已栅格化为本地 PNG，按上市信息与公司公告逐一核对后收录。映射保留上游返回类型、源文件摘要和发行方核验链接。
- 图标用于识别各自的币种、上市公司或基金发行方。品牌标志归各权利人所有。开源图标的许可和上游声明与图标一并保留。
- ASML、SK 海力士和伯克希尔·哈撒韦的 PNG 使用 Wikimedia Commons 的标志预览图，来源分别为 [ASML](https://commons.wikimedia.org/wiki/File:ASML_Holding_N.V._logo.svg)、[SK 海力士](https://commons.wikimedia.org/wiki/File:SK_Hynix.svg) 和 [伯克希尔·哈撒韦](https://commons.wikimedia.org/wiki/File:Berkshire.png)。
- company 图标来自 [LogoAPI 证券图标包](https://logoapi.sh/ticker/bundle/all.json)，按代码和发行人名称匹配美股目录，证券市场、币种和名称变动时不再沿用原映射。ETF 使用发行方标志，图标库许可证见同目录声明。
- 部分美股和港股 company 图标来自 [TradingView 证券图标](https://s3-symbol-logo.tradingview.com/hsbc--big.svg)，按交易所代码、币种、证券类别和名称核对后收录，逐条来源和发行人全称保留在映射文件。
- 新增部分美股和港股图标时，分别核对 TradingView 及 Yahoo Finance 的交易所代码、币种、证券类型和英文名称，交叉核对链接记录在映射文件中。
