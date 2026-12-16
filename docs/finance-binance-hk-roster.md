# 币安港股直接证券目录

## 币安市场分类（格式 3，v0.2.5 起）

直接按币安 [Stocks](https://www.binance.com/en/markets/tradfi-HK-Stocks) 和 [ETFs](https://www.binance.com/en/markets/tradfi-HK-ETFs) 两个市场标签导入，保留屏幕所示代码、名称和分组。2026-12-15 UTC 的捕获为 915 条 Stocks、100 条 ETFs，共 1,015 个代码。ETF 栏采用币安显示分类；不能将目录理解成实时、个别地区或账户可下单的标的。

从 v0.2.12 起，本机正式版和开发副本都可以直接读取项目根目录的 `PersonalOS\data`，或 `%LOCALAPPDATA%\PersonalOS\data` 根目录；不用挪进 `test`，不需要 API Key 或目录环境开关。历史源的凭据独立配置；报价缺失是正常的空态。旧格式 1、2 仍可读，但未分类的旧快照条目不会混进「股票 / ETF」。

## 直接使用币安快照（格式 2）

港股目录可以直接读取[币安交易参数 → Stocks → HK Stocks](https://www.binance.com/en/trade-parameters?biz=hkstocks)的本机快照，不请求 API、不要求 Key，不拿港交所名单删减或补充。每个有名称和 HKD 标记的原始五位代码都保留；仅当代码与本地另一个市场的既有标的发生实际身份冲突，才不会覆盖旧标的。参数表不是实时交易状态，不表示某账户、地区或时段可以买卖。美国目录和行情规则不变。

把已准备好的 `finance_binance_hk_roster.json` 放到测试版的 `%LOCALAPPDATA%\PersonalOS\data\test`（正式本机实例为 `data\local`）。有自定义数据根目录时，使用该目录下的 `test` 或 `local`。在仓库目录运行：

```powershell
$env:PERSONALOS_TRADFI_AUTHORIZED_SNAPSHOTS = '1'
.\启动测试版.cmd
```

已有成品 JSON 不需要转换。下方仅为维护者提供单行格式示意，不是可用的快照；准备新快照时填真实名称、UTC 抓取时间、源表 SHA-256 与行数：

```json
{
  "schema": 2,
  "product": "stocks",
  "scope": "binance_hk_stocks_trade_parameters",
  "venue": "HKEX",
  "currency": "HKD",
  "currentTradabilityVerified": false,
  "binance": {
    "url": "https://www.binance.com/en/trade-parameters?biz=hkstocks",
    "sha256": "<原始捕获文件的 64 位小写十六进制摘要>",
    "capturedAtUtc": "<UTC ISO 时间，含 Z>",
    "rows": 1
  },
  "rows": {
    "00001": {"name": "<币安表内名称>", "currency": "HKD"}
  }
}
```

不需要 `hkex`、`hkexSupplement` 或 `review`。有重复、计数错误或无效行时不加载整个快照，不用残缺数据冒充完整目录。只在已开启授权开关的非同步本机或测试实例读取，不随 Git、Release 或同步分发。

进入「金融 → 市场 → 传统金融」，筛选「香港证券」会显示全部港股区条目，包括已经确认分类的香港 ETF。未知细类的条目显示为「香港证券」，不会猜成股票或 ETF，也不会开启报价。名称以币安表为准，原有分类、旧收藏和旧详情地址保留；可以用原有四位代码或币安五位原代码搜索。

## 旧版交叉核对快照（格式 1）

以下是历史核对记录及旧格式的可选维护说明，不是新格式的使用前提。

[币安交易参数 → Stocks → HK Stocks](https://www.binance.com/en/trade-parameters?biz=hkstocks) 于 2026-12-15 12:11 UTC 抓取公开表格 51 页、1,013 条。这里用这份表确认币安直接产品范围，用[港交所全市场证券名单](https://www.hkex.com.hk/Services/Trading/Securities/Securities-Lists?sc_lang=en)核对同一五位柜台代码、HKD 币种、每手股数和证券类型。港交所上市本身不能加入币安目录。币安参数页不提供交易状态或账户、地区资格，不能当成实时可下单清单。

下列数字属于一次离线对账，不是默认内置数据。只有在你持有允许核对、保存和本地显示的授权数据时，才生成和启用本机快照。原表及逐条衍生目录不随 Git 或 Release 分发。

- 收录 1,010 条：普通股 903（主板及 GEM）、ETF 75、REIT 7、杠杆与反向 ETP 23、投资公司 1、存托凭证 1。后四类是直接持有的场内证券份额/凭证，分别显示，不把它们写成普通股或 ETF，也不是币安合约或代币化股票。
- `02956` 已结束的临时柜台未出现在当日港交所名单；保留它的常设柜台 `01351`（独立匹配）。[港交所交易安排](https://www.hkex.com.hk/eng/market/sec_tradinfo/tradarng/tradarng_news/currentmonth/e2956p_261202.htm)
- `02963` 是 `01440` 股份分拆的临时平行柜台，保留有独立币安记录的常设柜台，不算作另一只股票。[港交所平行交易公告](https://www.hkex.com.hk/eng/market/sec_tradinfo/tradarng/tradarng_news/currentmonth/e2963i_261203.htm)
- `07799`（CSOP MicroStrategy 2x ETP）的每手股数两边不一致（币安 10，港交所 1），暂不收录。没有用相似标的、永续合约或另一个交易代码顶替。
- `06063` 仍是同一个柜台，按港交所更新后的简称 CHINA DAIRY 显示。[港交所更名公告](https://www.hkex.com.hk/eng/market/sec_tradinfo/tradarng/tradarng_news/currentmonth/e6063a_261209.htm)
- `00290`、`03788`、`06608` 的 ISIN 未公开；[港交所补充表](https://www.hkex.com.hk/-/media/HKEX-Market/Services/Trading/Securities/Securities-Lists/ISINs-assigned-by-Other-Numbering-Agencies/isino.xls)确认它们是普通股，仍须通过精确柜台、币种与手数核对。不填造 ISIN。

在 PersonalOS 中按原有四位代码（例如 `0700`）或币安表上的五位代码（`00700`）可搜索同一标的；真实五位柜台不会截短。不会自动把人民币柜台并作港币柜台。原市场历史档案、旧收藏和旧详情地址保留。这次只扩展目录，不补价格，不给新标的自动打开付费行情接入。没有可信原市场行情时照常显示暂无数据。

### 从快照复核

用有权处理的同一版本 HKEX XLSX（可带上同次补充 `isino.xls`）和币安 HK Stocks 表格的逐页 TSV，列名依次为 `page`、`row`、`code`、`name`、`Min. Order Size`、`Lot Size`、`Min. Price Movement`、`Max. Number of Open Orders`。前四列为从 1 开始的页码、页内行号、表中原始代码和简称；其余列按原文保留。当前应用不在用户浏览时抓官网；以下是维护者可选的离线核对，需 `openpyxl`，解析可选的 `isino.xls` 需 `xlrd`：

```powershell
python -m scripts.reconcile_binance_hk --binance .\binance-hk-parameters.tsv --captured-at-utc 2026-12-15T12:11:31.230Z --hkex .\ListOfSecurities.xlsx --hkex-supplement .\isino.xls --expected-rows 1013 --output "$env:LOCALAPPDATA\PersonalOS\data\test\finance_binance_hk_roster.json"
```

更新快照前审查程序报告的缺漏、板手和分类差异，不把其他币种、待核临时柜台或未来生效记录直接发布进目录。

授权配置及美股对账见[传统金融对账口径](./finance-binance-catalog.md#v023-交易参数离线核对)。
