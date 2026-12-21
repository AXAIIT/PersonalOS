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

- MBGL 使用 Mobility Global 投资者关系站的 Apple touch icon（PNG，SHA-256：b971e3544058f84cf67b9a07fb49f07d3f01ea5d01f22e4ea244497fd3b98ee9）；公司 FAQ 核实 NYSE: MBGL。
- MAGN 使用 [Eulerpool Logo API](https://api.eulerpool.com/api/1/logo/ticker/MAGN) 返回的 128px WebP，转换为本地 PNG；图样与 Magnera 2026 年年报中的现行几何标志核对，SEC 公告确认 NYSE: MAGN。WebP SHA-256：AFE0C0E2BD863A61FC088ABC8FBF9332087BF11C735E27B7C797432E50F69B9；PNG SHA-256：97171A13B3390E25F1EF9304BAD2E63E804DE8157E8E2697441B016699A15F53。
- KDK 使用 Kodiak AI 官网现行 icon1.png（PNG，SHA-256：5f52aafa99cce2ac2b32958040f0e514becf12a84dafa865146f5864c5030a9a）；以公司官网和 SEC 2026 年 Form 10-Q 核实 Nasdaq: KDK。
- KYNB 使用公司投资者关系站的 Kyntra BIO SVG。源 SVG SHA-256：937d0b10023f00083efffdfde9936c9dc274d0c2750dec122aecd593354d4040；去除文件末尾空格后的本地 SVG SHA-256：7b971cbf216b7483cc479b25f9a9e9aa6614f0813293e0ca937ebb5be5f66059。公司投资者 FAQ 核实 Nasdaq: KYNB。
- MYSE 使用 Myseum.AI 官网当前 favicon PNG（SHA-256：41befe469d95fb81a0c1a53964402671c59a9a87bf893809f03e025dec2c2f2a）；以公司投资者关系页及 SEC 更名公告核实 Nasdaq: MYSE。
- NEXM 使用 NexMetals Mining 官网 Apple touch icon JPEG（SHA-256：5b8e188d2abf04ca673d78ca44b3da5501e6296c79a38817da2558a4429a222b）；公司 2026 年投资者简报核实 Nasdaq: NEXM。
- NEXR 使用 Nexera Technologies 官网现行 icon PNG（SHA-256：5ebf9c8e7fa3bc658b06411b3a550cbb8e1574f0124949b518c936d1686e3596）；公司投资者关系页核实 Nasdaq: NEXR。
- RNTX 使用 Rein Therapeutics 官网当前 favicon PNG（SHA-256：a41ff09e433b05ba6fc821f88537a8a96363529dbb2eb07ed8776a16d8cdf099）；公司投资者 FAQ 核实 Nasdaq: RNTX。
- XXI 使用 Twenty One Capital 官网 favicon SVG 栅格化为本地 PNG。源 SVG SHA-256：cf790bc1989753c77dea5f86c5819f9e126378eeb0a398dfd4b21be2e6431409；本地 PNG SHA-256：d62963f829c5c691702667dd7372826be2f1be55abaeb3610a08c3e8e33bb745；公司投资者页核实 NYSE: XXI。

- 0668 使用安克创新 2026 年港交所全球发售文件第 1 页的 ANKER Innovations 字标，裁切为本地 PNG；港交所文件标示代码 00668。来源 PDF SHA-256：48F6BC4233214978E34A8A98D009577BBBE4C85190ED2336092F6D11A908F68F；本地 PNG SHA-256：8F1BB0154D33958EFD89D7089D835C31A21AC8230D87323D39D9A5733B738FAA。
- 0659 使用 CTF Services 官网现行 `logo.svg`，SVG SHA-256：572D969629803BC3F2A69FE741048D1CBF8380E3DDCB2DD43F47D864A8A2FA7C；公司官网与港交所资料核实代码 00659。
- 0506 使用中国食品 2026 年港交所通知信第 1 页展示的 COFCO 公司标志，裁切为本地 PNG；同页标示 China Foods Limited 与代码 506。来源 PDF SHA-256：86967EC6420CF3C48402C00C428DB4BB4EDE5A97C8F0E2731BFAEC7E33EE1C08；本地 PNG SHA-256：956048A46739F40DC78C3FC0A6CF5E0042AA141B04045E41E1EEE8E49E906E83。
- 0537 使用 RIGOL 官网现行 `RIGOL-logotype.svg`，SVG SHA-256：1D234275FA8AA5CA020E3FECEAD49863776C3E6C02B466FC4048453A0D383117；RIGOL 官方上市公告核实 HKEX: 00537。
- 0636 使用 KLN 官网现行 `logo.png`，PNG SHA-256：54B4F7D16F43A7B3D19FBB4D8FA3FE10B16024ED3EF83750AD2E4ACBD7A14DE4；公司官网核实 HKEX: 0636。

- 0133 使用招商局中国基金 2025 年中期报告第 1 页的公司徽标原图裁切，港交所文件同时标示中文公司名与股份代号 133。来源 PDF SHA-256：32F73D6D4355F78D911AA4060A2607947B29C6E1B9A00B0807CB03CF3991CF2D；本地 PNG SHA-256：D915D74F571FF51B4F8441FDCEE0A80CE70E8477528AFE96195B01114E4EC011。
- 0370 使用香港机器人集团控股有限公司 2026 年港交所公告页首的 HKR 公司标志，文件标示代码 370。来源 PDF SHA-256：8F0E811FC5BF8C68C21212605BF2D0FFFC09DBB62CB4859E851486C57545DCA0；本地 PNG SHA-256：F988B43129EBA4948203C23365B3CEE23430468BCF5A58269BA79ADB7BE0B646。
- 0501 使用 OmniVision Integrated Circuits Group 2026 年港交所公告中的原公司标志，裁切其银色 O 形标志；公告标示股票代码 0501。来源 PDF SHA-256：50A18D57F9C6B6ADAAEBF3D719A4A8CA6808E5E6C439700AC28D8612413FBF92；本地 PNG SHA-256：2659B1221BD05C6D90C23B0D46F535F48BFA8ABE37E8CEFC8152CCB92A36CDA4。
- 0625 使用 SHEIN Global Holdings 官网的官方 196×196 favicon（PNG，SHA-256：3AC8D5C298FC4157A9FD47E79988288CA3E1B92875C3DFFAAF5CB4CBFE5B51D3）；公司投资者 FAQ 核实 HKEX: 0625。

- 0616 使用 Asset Chain Limited 官网 192×192 公司图标（PNG，SHA-256：7303E649D260EDF96EABCB1DD972A0EFE4C6D1BF4B5707B96CFCBFA1945C1327）；官网公司资料核实 HKEX: 0616。
- 1115 使用 5100 Xizang Glacier Company Limited 2025 年报封面的现行 5100 标志，按原始 PDF 页面裁切为本地 PNG。年报封面标示公司名称和股份代号 1115。来源 PDF SHA-256：00D43E464BD9FCF187858D2A10C5E1063943E2B357DD0F80900BB8593BCD56AC；本地 PNG SHA-256：40FFB5AF8D6AC116B6A793ED83B388D8A93FD4D12A4E8C35C4E84DE67110EE6A。
- 1725 使用 China Strategic Technology Group 官网当前 favicon 的 PNG 内容；官网介绍及港交所 2025 年报核实 HKEX: 1725。原始端点为 `.ico`，响应正文为 PNG；原始和本地 PNG SHA-256：75C7EE1F2C15BA701612095F71E456333382215A6B7373D2DD7923C1A4EC325F。
- 1191 使用 Crealights 官网标注为 `logo` 的现行公司字标（PNG，SHA-256：628FBE66D9DB993FEFABB704E0CC6EB9B3EE5F8131D586A17F36E391C69F295C）；港交所全球发售文件核实 Crealights Technology Co., Ltd. 与股份代号 1191。
- 1256 使用 ESWIN Computing 官网现行 favicon，从 ICO 中提取 48×48 PNG。ICO 原图 SHA-256：C6D5B0D2F52AA85EC6DAB93B3ED1FF9B0F48778682F167939429C3C55774B8B6；本地 PNG SHA-256：36BE585AA4CA1A223FCD7AA3DDC4F13E2170270426B88490D3A808E87D3DB705。官网新闻核实 ESWIN Computing 于 2026 年以代码 01256.HK 上市。
- 1313 使用 China Resources Building Materials Technology 官网 favicon，从 ICO 中提取 48×48 PNG。ICO 原图 SHA-256：2CADFA5F955212276E048B2753D08F3FCDFC8CD11079ACB432F851112CD540E96；本地 PNG SHA-256：C947516FE4194A55B4617FF5F67B5D3FCA3B8CDD9533B145BB9D2876A92EEC77。港交所 2025 年文件核实现行公司名称、代码 01313 及橙色山峰标志。
- 1377 使用 DTECH 官网现行 `logo.png`（PNG，SHA-256：CDD0705CBD1735BC45C6EF79EEB1671C0FBA01EAC32A4D9D9F09439D1DCAEF31）；港交所 2026 年中期报告核实 Guangdong Dtech Technology Co., Ltd.、公司网址及代码 01377。
- 2636 使用 Transsion 官网现行 `logo-black.svg` 公司字标（SVG，SHA-256：37AC109CBD791078358EEEDA68A0CB12D85D54BF0F9241AB3F0D7D5E7C003230）；公司官网核实 Shenzhen Transsion Holdings Co., Ltd. 同时于港交所主板以 02636.HK 上市。
- 3228 使用 Kinwong 官网现行 `icon-logo-3.svg` 公司标志（SVG，SHA-256：9D189540A899FB92D21FA4C63771B2FE98D6FADEF50B7FF0456492264A4789AC）；公司官网及港交所 2026 年第三季度报告核实 Shenzhen Kinwong Electronic Co., Ltd. 与股份代号 03228。
- 3661 使用 SGMicro 官网现行 48×48 favicon，从 ICO 中提取 PNG。ICO 原图 SHA-256：07E3D78726184B00648E966B5B67BFF866B79BA467362EDC6F0A93BB7C0BF70C；本地 PNG SHA-256：92C7D2A3506355CFDCAE2D3C1BD288D52B62359DA28BEC40C34F11918FD1A0B5。公司官网核实 SG Micro Corp. 于 2026 年在港交所主板以 03661.HK 上市。
- 3752 使用 ROKAE (Shandong) Robotics Group Inc. 港交所通函第 5 页的现行红色 ROKAE 字标，文件标示股份代号 3752。来源 PDF SHA-256：AC94980CBCCA215AEB70634390AA8A6D0E659FA83059248AB90F8BEE889AED95；本地 PNG SHA-256：388D4EDC3DA32C777092B2B9684C5B856598FBC7C494D0059549DAFA776D930C。
- 3757 使用 RoboTechnik Intelligent Technology Co., Ltd. 港交所公告首页的现行蓝色标志，文件标示股份代号 03757。来源 PDF SHA-256：C70C82839A83C5BA310925E7334AE1DCACA5760FC5322245DC7DF5AB911CA15A；本地 PNG SHA-256：3665228979C60E7C19798BFDAACB1C99512CE29CCA72B4C3717D95ECC67E2E87B。
- 6067 使用 Shenzhen Senior Technology Material Co., Ltd. 港交所通函首页的 SENIOR 标志，文件标示股份代号 6067。来源 PDF SHA-256：924B2215D8ABBDB571C098B3F14CC9143AB1AF29E407A06A2B2ADB93E2F0C163；本地 PNG SHA-256：9219C034C10F45F030F3F12B9216E36EA19EFD6B9EF5E4DB4B7D26DCD5422F4E。
- 3308 使用中际旭创 2026 年港交所第三季度报告首页的蓝红公司标志，报告标示 Zhongji Innolight Co., Ltd. 与股份代号 3308。来源 PDF SHA-256：FF0DB34420D45A270B75D30B1CC7BB1A23C69DE96A13612D07165BA5596B983E；本地 PNG SHA-256：DBE9BD96E0993FD62CF974F08507183AC36C1E7BFC8D61CDC2AFE1DCAD195711。
- 6880 使用 Momenta 官网当前 `Momenta_Logo.png` 中的蓝色图形标志；官网上市公告核实 Momenta 于港交所上市，代码 6880。原图 PNG SHA-256：6DB903E216EFF0CD17BA495EA9C0E6587C680708F59B988F6EBC3487558280DC；本地 PNG SHA-256：EE79974FB9318669EFB648F364E422ADCD323F4F51388996CEFF0139DB50FFD5。
- 9615 使用 Mech-Mind 官网现行 favicon，从 ICO 转换为 PNG；港交所公告核实 Mech-Mind Robotics Technologies Co., Ltd. 与股份代号 09615。来源 ICO SHA-256：303634235040DBB483C8FF4C3C81D911ABCE0F30A58BDFED25280B17B0DF4796；本地 PNG SHA-256：7F70308FAD892CB84B221583D9DD139A7A4F26426B003A3AFFEB4BE4946FE6AD。
- 9976 使用深圳市江波龙电子股份有限公司 2026 年港交所第三季度报告首页的 longsys 标志，报告标示股份代号 09976。来源 PDF SHA-256：1B1F62583CF8DF1FDC018C08505D6AEF7D81D5A46D64D08A0730E54E5D1F58D；本地 PNG SHA-256：6E0DE696FB294908CF2D45C1CA384C77FFDC8CDFE25F4A6ADA3BB246E222D7E9。
- 1392 使用 HQVT 官网当前白色公司图形标志，置于深蓝底以保证列表中的可见度；官网公司介绍核实 Shenzhen HQVT Technology Co., Ltd. 与 HKEX: 1392。来源 PNG SHA-256：7DAF7741FD5DB26A67000252946AB055D0E14AA105AA87276CF91D5EF6A5259F；本地 PNG SHA-256：B9E8FA02C3F3C31E45ED3E2E408D21D94707FCACFAFDA8285880E52B89D30546。
- 1660 使用 Seven Elements Investment Holdings Limited 2026/27 中期报告封面上的现行公司图标，报告同时标示股份代号 1660。来源 PDF SHA-256：37723B8980C3BFF8DACCE7E0D4FB7DE721CC8A67706598DD8DD0E49E48C68130；本地 PNG SHA-256：D1A1A0E21E5C71F411C2AAB8E9A36650152013C75BDDAD222A26886ED36D2032。
- 1770 使用 DKE 东方科脉 2026 年港交所中期报告封面的现行标志，报告标示 DKE Holding Company Limited 与股份代号 1770。来源 PDF SHA-256：3405309E42D0605BFD9F8BCD396A49C1824B1C733053F116C58DB155008DA2D2；本地 PNG SHA-256：73712B7FC9D30A1350CA1A4AFE89548F52EB2320EFE69BF8622BF4DF6A0B20A2。
- 1815 使用 Mount Everest Gold Group Company Limited 2025 年港交所中期报告首页的 EVEREST GOLD 山峰标志，报告标示股份代号 1815。来源 PDF SHA-256：78E0A8E71C1106F8244F42DABDFACAB0CB84E24CD6CF5E0D463C0AE690DCD9CC；本地 PNG SHA-256：9E7B605083DF7A6FD49C6A6F9D9485974DF2DBB7CA44354F392E8BBB80135BF4。
