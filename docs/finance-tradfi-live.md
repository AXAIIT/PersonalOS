# 传统金融：目录、实时成交和历史行情

入口：**金融 → 币安 → 传统金融**。币安简中公开页面提供目录和默认排列，不提供 PersonalOS 当前的原市场历史档案。股票、ETF 在原市场交易，币安直接股票产品的报价、代币化股票和永续合约不能替代原市场成交。现有证券身份、目录、历史库和收藏不改变。

| 数据 | 实际来源 | 用途与限制 |
| --- | --- | --- |
| 四类目录 | 已核验的币安公开目录和本机审核后的市场文件 | 不代表账户权限、即时交易状态或已有报价 |
| 美股股票及 ETF 上笔成交 | [Alpaca 最新成交 API](https://docs.alpaca.markets/us/reference/stocklatesttrades-1)，复用现有 Key ID 和 Secret | [Basic 的实时覆盖为 IEX](https://docs.alpaca.markets/us/docs/about-market-data-api)，不是全美综合成交；不保证每只标的每分钟都有成交 |
| 港股股票及 ETF 原市场上笔成交 | [Alpaca HKEX (`xhkg`) 最新成交](https://docs.alpaca.markets/us/reference/stockv3latesttrades)，需有账户的对应订阅 | 美股 Basic 不保证可读 HKEX；需明确设置 `ALPACA_HK_LIVE=1`，成功才显示对应证券的交易时间 |
| 完成日线 | 本机归档优先；美股 Alpaca SIP 完成日线、港股可继续用 [Twelve Data 日终](https://support.twelvedata.com/en/articles/12682324-end-of-day-eod-pricing-market-data) | 不把上笔成交变成整天或小时线，不覆盖档案，也不把日线冒充实时 |
| 币安 Stocks API | [币安开发者说明](https://developers.binance.com/zh-CN/docs/catalog/advanced-trading-stocks-trading/api/rest-api/market-data) | 需要币安 Key；返回单个美股代码近约 5 秒内的最佳买卖价，不是原股最新成交，不拿它给港股或 K 线补位 |

应用只在本机管理员看盘时刷新已选及可见证券，最多 30 只，切到后台时暂停。展示更新时间和来源；超过一分钟的上笔成交不作为实时状态，也不表示休市。

代码不唯一、上市市场暂不支持或证券身份不吻合的不会强行获取。例如旧本机目录可能把 `PCG` 写成公用事业子公司，但 [SEC 披露](https://www.sec.gov/Archives/edgar/data/1004980/000100498026000048/pcg-20260630.htm)显示对应的是上市母公司的普通股；该目录行暂不接入 Alpaca。

港股若没有 Alpaca 对应权限，原来的档案与日终来源仍可用。另一个可评估的授权方案是[富途 OpenD](https://openapi.futunn.com/futu-api-doc/quote/get-stock-quote.html)：需要本机运行 OpenD 并使用相应[行情权限](https://openapi.futunn.com/futu-api-doc/intro/authority.html)，不属于本版默认依赖。账号和交易所权益以你自己的配置和订阅为准；不需要把密钥发给别人。

## 怎么验收

1. 在本机测试版沿用你的 `APCA_API_KEY_ID`、`APCA_API_SECRET_KEY`。登录本机管理员后，从传统金融打开 `AAPL` 或 `QQQ`；请看所显示的 **成交时间**，不要把页面刷新时间当成成交时间。美股休市或 IEX 暂无新成交时，可能只显示上次成交或日线。
2. 仅在确认这组密钥有 HKEX 对应订阅后，设置 `ALPACA_HK_LIVE=1` 并重启，再看港股股票 `0700`、港股 ETF `2800`。如果显示「未授权」，先核对账户权限；目录里有它不代表订阅已覆盖。
3. 在桌面和手机宽度分别切换分类、搜索和滚动列表，最新成交只更新对应标的的价格，不应跳回顶部，也不改变右侧的历史 K 线。无密钥、无权限或上游暂不可用时，保留原有档案与适用的日线来源。

不要把密钥发到聊天、提交到 GitHub 或放到可公开访问的服务端。新接口不下单，也不读取账户持仓。
