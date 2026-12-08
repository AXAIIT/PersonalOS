# PersonalOS 金融模块实施方案

## 1. 建设目标

建设网页版的公开行情终端。金融模块设「市场」和「投资策略」两个子模块。市场把交易对目录与看盘合在一个页面，支持现货、合约、期权和 Alpha，保留币安与欧易官网入口。遇到地区限制或接口故障，页面显示数据源状态并提供原站入口。交易与个人账户操作在交易所原站完成。

沿用 Django、Waitress、`/finance/`、模块启停和 PersonalOS 界面。「投资策略」首篇以七个指数的历史月线说明定投机制，提供可交互的历史回放、滚动比较和参数演示。

方案制定时，现货公开价格、交易对信息和 K 线接口返回 HTTP 200，Chrome 收到 BTC/USDT 逐笔成交。现货主 API 域名及两个合约探测返回 HTTP 451，期权探测遇到 TLS 握手失败。各产品单独验收。[公开行情](https://developers.binance.com/en/docs/products/spot/faqs/market_data_only) · [币安 API 目录](https://developers.binance.com/en/docs/catalog)

## 2. 功能覆盖与开发顺序

| 阶段 | 展示内容 | 验收 |
| --- | --- | --- |
| 一 · 现货看盘 | 全量可交易现货、搜索、计价币筛选、自选、涨跌榜和成交额排行。详情包括最新价、24 小时涨跌及高低价、成交额、K 线、成交量、盘口和逐笔成交。 | 默认 BTC/USDT，初始自选 BTC/USDT、ETH/USDT、BNB/USDT。任意受支持交易对可以打开。切换交易对、周期、主题时数据对应，断线显示最近快照与更新时间。 |
| 二 · 合约、期权与专业看盘 | U 本位和币本位永续与交割合约，标记价、指数价、资金费率、结算时间、未平仓量及多空统计。期权按标的和到期日展示行权价、看涨看跌报价、隐含波动率及可取得的 Greeks。扩充深度图、技术指标和价格提醒。 | 各市场分别验证目录、详情、刷新和断线。独立标注标记价、指数价和成交价。提醒仅在行情新鲜且页面运行时对同一次阈值跨越提示一次。受限市场显示说明和原站入口。 |
| 三 · 其他公开市场 | Alpha 代币与交易对目录、币种资料和行情。后续按官方公开接口接入经过验证的其他产品。 | 核对数据来源、可用性和单位，逐产品记录真实数据验收结果。 |
| 四 · 投资策略 | 提供策略目录与独立文章。首篇为《定投真的能穿越牛熊吗？》，附章节时间戳、历史快照和交互图表。 | 从金融页进入目录并打开文章。通过直链打开文章，在桌面和手机切换指数、起始月、持有年数与结果口径。 |

[合约行情](https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/rest-api/market-data) · [期权行情](https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-options/api/rest-api/market-data) · [股票行情](https://developers.binance.com/en/docs/catalog/advanced-trading-stocks-trading/api/rest-api/market-data)

## 3. 实现规格

- `/finance/` 打开市场工作区，默认显示 BTC/USDT。宽屏并排显示交易对和看盘区，窄屏上下排列，选择交易对后定位到看盘区。在同一市场内切换交易对时保留筛选与分页。旧交易对直链 `/finance/market/<market>/<symbol>/` 仍能打开同一工作区，并定位到该交易对。`/finance/strategy/` 为策略目录，`/finance/strategy/<slug>/` 为文章详情。模块停用后页面和行情接口同时关闭。
- 新文章在 [策略目录定义](./portal/finance_strategies.py) 登记唯一标识、标题、摘要和模板，模板继承 `portal/finance_strategy.html`。目录自动显示登记的文章，每篇可按需加载自己的数据和交互资源。
- K 线周期为 `1m`、`5m`、`15m`、`1h`、`4h`、`1d`，默认 `15m`。本地打包 Apache 2.0 许可的 Lightweight Charts v5.3.0，保留许可证和署名。图表库绘制 PersonalOS 传入的币安数据，无需 TradingView 账户或订阅。功能图标沿用 Lucide。[图表库版本](https://github.com/tradingview/lightweight-charts/releases/tag/v5.3.0) · [产品说明](https://tradingview.github.io/lightweight-charts/docs/product-comparison)
- `/finance/api/v1/markets/` 返回目录和行情快照，`/finance/api/v1/market/<market>/<symbol>/` 返回详情。首屏加载 300 根 K 线、20 档盘口和 50 笔成交。只接受已知市场、交易对和周期，分别返回来源、数据时间、状态，价格与数量保留十进制字符串。
- Django 使用固定的官方 REST 地址。现货使用 `exchangeInfo`、`ticker/24hr`、`klines`、`depth`、`trades`。浏览器直连 `data-stream.binance.vision`，市场列表和看盘区复用一条连接。列表订阅当前可见交易对，看盘区订阅所选交易对。切换时撤销旧订阅，忽略旧交易对或周期的迟到数据。
- 首版盘口使用 20 档完整推送。专业深度图使用 REST 快照和增量序号合并，序号断开后重新取快照。K 线按交易对、周期和开盘时间更新。成交按交易对及成交 ID 去重。[盘口同步规则](https://developers.binance.com/en/docs/products/spot/web-socket-streams#how-to-manage-a-local-order-book-correctly)
- 重连间隔按 1、2、4、8、16、30 秒加抖动。恢复时补快照。断线可见页每 15 秒取快照，隐藏超过 30 秒时关闭连接并暂停请求。目录缓存 10 分钟，快照缓存 5 秒，同键请求合并。429 遵守 `Retry-After`，451 显示不可达，超时保留最近数据并标为过期。逐笔数据不写入现有 SQLite。

## 4. 验收与发布

- 自动测试覆盖价格精度、行情口径、成交去重、盘口顺序、K 线更新、切换后的旧消息、断线、限流、HTTP 451、TLS 错误及缺失字段。验证市场、交易对直链和投资策略路由，以及退役路由返回 404。
- Chrome 从工作台、侧栏与直链验证，覆盖 320、390、1024、1440 px、浅暗主题、图表交互、键盘和自选。现货实时链路至少验证 15 分钟并主动断网恢复。其他市场按相同产品、周期和口径对照币安。
- 每阶段按仓库规定发布稳定标签与 Release，先在隔离环境验证。日常版由用户选择时间启动。公开行情标注数据来源和访问状态。

## 5. 当前落地范围

| 功能 | 当前结果 |
| --- | --- |
| 现货 | 上线市场搜索、自选、排序、K 线和成交量、盘口、逐笔成交、累计深度及页面内价格提醒。 |
| Alpha | 接入代币和交易对目录、行情快照、K 线、盘口、聚合成交及币安提供的代币指标。 |
| U 本位、币本位、期权 | 提供市场入口和官方 REST 读取路径。此前在本机验收环境收到 HTTP 451。页面显示访问状态并提供对应原站链接。 |
| 投资策略 | 可从金融导航进入，每篇文章有独立入口。定投文章提供成本演示、历史路径回放、五年到十五年滚动比较、新增投入占比和案例结果。 |
