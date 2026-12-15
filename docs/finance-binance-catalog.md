# 币安传统金融对账口径

2026-12-15 核对：应用中的原股/ETF 240 → 449（新增美股 151、美国 ETF 55、港股 1、香港 ETF 2；其中 STX 是另经 Nasdaq 验证的 bStock 原标的，不计入 205 只美股直股公告缺口）；含商品、外汇和未上市参考项的目录总数 252 → 461。

- 美股：按 [9 月 21 日公告](https://www.binance.com/en/square/post/368979201431387)、[12 月 3 日公告](https://www.binance.com/en/support/announcement/detail/986b1f7331e34da19c4e84eac2fe569f) 和 [Nasdaq Trader 交易所名录字段](https://www.nasdaqtrader.com/Trader.aspx?id=SymbolDirDefs)，核对公告所列 229 个代码，24 个已在原目录。比对的是公布范围，不是当前可交易状态。
- 香港：参考 [币安港股发布说明](https://www.binance.com/en/support/announcement/detail/bacc7186b9bf46889f081561d8d7ff22)、[币安研究列举的明确代码](https://www.binance.com/zh-TC/research/projects/hk-stocks-and-multi-asset-diversification) 及港交所/发行人资料，新增 0939、2800、3033。不是香港全部证券，也不是币安全部港股。
- bStocks 与 USDⓈ-M 永续分开。例：ZHONGJIB 是指向 3308.HK 的代币，并不是深市 300308.A 股。不要由代币或合约报价补原股日线。28 份币安公开准入公告中的 125 个代币底层 ISIN 另列在[代币准入交叉引用](../portal/finance_binance_bstocks_admission.json)，这不是现货当前可交易清单。每条已新增标的的依据及原名录文件哈希见 [可机读对账清单](../portal/finance_catalog_provenance.json)。

## 读当前直股名单

[Binance Stocks Exchange Info](https://developers.binance.com/en/docs/catalog/advanced-trading-stocks-trading/api/rest-api/market-data) 当前公开文档描述 **美股**，只读请求需要 API Key header，不需 API Secret，不代表香港名单或证券类别。在有资格访问币安的环境里，使用该账户的只读密钥；不要发到聊天或提交到仓库。

```powershell
$env:BINANCE_STOCKS_CATALOG_KEY = Read-Host 'Binance Stocks 只读 API Key' -MaskInput
conda run -n PersonalOS --no-capture-output python -s manage.py audit_binance_tradfi --fetch stocks nasdaq other | Out-File -Encoding utf8 .\stocks-catalog-audit.json
Remove-Item Env:BINANCE_STOCKS_CATALOG_KEY
```

如果已有保存的官方名单，可完全离线使用 `--stocks-file`、`--nasdaq-file`、`--other-file`。bStocks 和期货分别使用 `--tokenized-file`、`--futures-file`（或者显式 `--fetch tokenized`、`--fetch futures`）。每份名单单列，记录哈希；账号权限、HTTP 451 或目录无法匹配时会报错或列为待核，不会自动删目录、生成走势图或重试其他站点。

实现参考 [币安官方独立 Stocks SDK](https://github.com/binance/binance-connector-python/tree/master/clients/stocks) 与 [CCXT 的独立 Stocks 类型](https://github.com/ccxt/ccxt/blob/v4.5.97/ts/src/binance.ts#L3424-L3483)。本地命令直接访问已文档化的只读接口，没有下单权限或签名流程。
