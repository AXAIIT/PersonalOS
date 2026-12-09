# PersonalOS 金融模块实施方案

## 1. 建设目标

建设网页版的公开行情终端。金融模块设「市场」和「投资策略」两个子模块。市场把交易对目录与看盘合在一个页面，提供币安现货和传统金融行情，保留币安与欧易官网入口。遇到地区限制或接口故障，页面显示数据源状态并提供原站入口。交易与个人账户操作在交易所原站完成。

沿用 Django、Waitress、`/finance/`、模块启停和 PersonalOS 界面。「投资策略」首篇以七个指数的历史月线说明定投机制，提供可交互的历史回放、滚动比较和参数演示。

传统金融使用 Binance Futures 的 TradFi 永续合约公开行情。报价是币安的合约成交价，指数价和标记价单独展示。币安目录决定当前可见标的，涵盖商品、股票、ETF 和外汇等类别。[币安 TradFi 合约行情说明](https://www.binance.com/en/support/faq/detail/fe7dcdf24f1943d98b368f5f9f744398)

## 2. 功能覆盖与开发顺序

| 阶段 | 展示内容 | 验收 |
| --- | --- | --- |
| 一 · 现货看盘 | 全量可交易现货、搜索、计价币筛选、自选、涨跌榜和成交额排行。详情包括最新价、24 小时涨跌及高低价、成交额、K 线、成交量、盘口和逐笔成交。 | 默认 BTC/USDT，初始自选 BTC/USDT、ETH/USDT、BNB/USDT。任意受支持交易对可以打开。切换交易对、周期、主题时数据对应，断线显示最近快照与更新时间。 |
| 二 · 传统金融 | 默认黄金 XAU/USDT。按资产类别筛选，支持代码搜索和常见资产的中文名搜索，展示行情、K 线、盘口、逐笔成交、标记价、指数价、资金费率、结算时间和未平仓量。 | 核对传统资产与加密合约的目录边界，验证股票、ETF、商品详情、周期切换和币安原站入口。 |
| 三 · 投资策略 | 提供策略目录与独立文章。首篇为《定投真的能穿越牛熊吗？》，附章节时间戳、历史快照和交互图表。 | 从金融页进入目录并打开文章。通过直链打开文章，在桌面和手机切换指数、起始月、持有年数与结果口径。 |

[现货公开行情](https://developers.binance.com/en/docs/products/spot/faqs/market_data_only) · [USDⓈ-M 公开行情](https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/rest-api/market-data)

## 3. 实现规格

- `/finance/` 打开现货工作区，默认显示 BTC/USDT。通过 `/finance/?market=tradfi` 进入传统金融。宽屏并排显示交易对和看盘区，窄屏上下排列，选择交易对后定位到看盘区。在同一市场内切换交易对时保留筛选与分页。现货和传统金融的交易对可以通过 `/finance/market/<market>/<symbol>/` 直达。`/finance/strategy/` 为策略目录，`/finance/strategy/<slug>/` 为文章详情。模块停用后页面和行情接口同时关闭。
- 新文章在 [策略目录定义](./portal/finance_strategies.py) 登记唯一标识、标题、摘要和模板，模板继承 `portal/finance_strategy.html`。目录自动显示登记的文章，每篇可按需加载自己的数据和交互资源。
- K 线周期为 `1m`、`5m`、`15m`、`1h`、`4h`、`1d`，默认 `15m`。本地打包 Apache 2.0 许可的 Lightweight Charts v5.3.0，保留许可证和署名。图表库绘制 PersonalOS 传入的币安数据，无需 TradingView 账户或订阅。功能图标沿用 Lucide。[图表库版本](https://github.com/tradingview/lightweight-charts/releases/tag/v5.3.0) · [产品说明](https://tradingview.github.io/lightweight-charts/docs/product-comparison)
- `/finance/api/v1/markets/` 并行请求目录和行情快照。`/finance/api/v1/market/<market>/<symbol>/` 返回详情，页面分别请求 `part=chart` 与 `part=activity`，独立渲染报价与 300 根 K 线、20 档盘口与 50 笔成交。冷启动验证现货交易对时按单个代码请求，全市场目录在后台独立加载。响应支持 gzip。只接受已知市场、交易对和周期，返回来源、数据时间和状态，价格与数量保留十进制字符串。
- Django 使用固定的官方 REST 地址。现货使用 `exchangeInfo`、`ticker/24hr`、`klines`、`depth`、`trades`。浏览器直连 `data-stream.binance.vision`，市场列表和看盘区复用一条连接。列表订阅当前可见交易对，看盘区订阅所选交易对。切换时撤销旧订阅，忽略旧交易对或周期的迟到数据。
- 传统金融从币安官网域名的 USDⓈ-M 公共行情读取 `TRADIFI_PERPETUAL` 目录与快照，可见页每 15 秒刷新，页面标注为「行情快照」。源站保留实际返回的计价币，成交额仅在同一计价币内比较。
- 首版盘口使用 20 档完整推送。专业深度图使用 REST 快照和增量序号合并，序号断开后重新取快照。K 线按交易对、周期和开盘时间更新。成交按交易对及成交 ID 去重。[盘口同步规则](https://developers.binance.com/en/docs/products/spot/web-socket-streams#how-to-manage-a-local-order-book-correctly)
- 重连间隔按 1、2、4、8、16、30 秒加抖动。恢复时补快照。断线可见页常规每 15 秒取快照，列表或 K 线临时缺失时优先补取。隐藏超过 30 秒时关闭连接并暂停请求。目录缓存 10 分钟，快照缓存 5 秒，同键请求合并。上游连接超时或网关故障时，公共 GET 可补试一次。429 遵守 `Retry-After`，451 显示不可达，超时保留最近数据并标为过期。逐笔数据不写入现有 SQLite。

## 4. 验收与发布

- 自动测试覆盖价格精度、行情口径、成交去重、盘口顺序、K 线更新、切换后的旧消息、断线、限流、HTTP 451、TLS 错误及缺失字段。验证市场、交易对直链和投资策略路由，以及退役路由返回 404。
- Chrome 从工作台、侧栏与直链验证，覆盖 320、390、1024、1440 px、浅暗主题、图表交互、键盘和自选。现货实时链路至少验证 15 分钟并主动断网恢复。其他市场按相同产品、周期和口径对照币安。
- 每阶段在 8781 开发副本验收，按仓库规定发布稳定标签和 Release，并部署到 8780 正式版复核入口。公开行情标注数据来源和访问状态。

## 5. 当前落地范围

| 功能 | 当前结果 |
| --- | --- |
| 现货 | 上线市场搜索、自选、排序、K 线和成交量、盘口、逐笔成交、累计深度及页面内价格提醒。 |
| 传统金融 | 接入币安公开 TradFi 永续行情，覆盖目录内可交易的传统资产，按类别筛选，显示合约报价及主要指标。旧加密合约、期权和 Alpha 市场路由已退役。 |
| 投资策略 | 可从金融导航进入，每篇文章有独立入口。定投文章提供成本演示、历史路径回放、五年到十五年滚动比较、新增投入占比和案例结果。 |
