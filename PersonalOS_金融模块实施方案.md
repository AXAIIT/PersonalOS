# PersonalOS 金融模块实施方案

## 1. 建设目标

建设网页版的币安只读终端。先交付现货看盘，再扩展合约、期权、其他市场和本机个人账户。币安官方接口能提供的数据在 PersonalOS 内展示。涉及地区、账户权限或缺少可用接口的内容显示具体状态，并提供币安对应页面。下单、撤单、兑换、申购、赎回、划转和提现在币安原站完成。

沿用 Django、Waitress、`/finance/`、模块启停和 PersonalOS 界面。公开行情直接展示，账户数据采用本机只读直连。

方案制定时，现货公开价格、交易对信息和 K 线接口返回 HTTP 200，Chrome 收到 BTC/USDT 逐笔成交。现货主 API 域名及两个合约探测返回 HTTP 451，期权探测遇到 TLS 握手失败。各产品单独验收。[公开行情](https://developers.binance.com/en/docs/products/spot/faqs/market_data_only) · [币安 API 目录](https://developers.binance.com/en/docs/catalog)

## 2. 功能覆盖与开发顺序

| 阶段 | 展示内容 | 验收 |
| --- | --- | --- |
| 一 · 现货看盘 | 全量可交易现货、搜索、计价币筛选、自选、涨跌榜和成交额排行。详情包括最新价、24 小时涨跌及高低价、成交额、K 线、成交量、盘口和逐笔成交。 | 默认 BTC/USDT，初始自选 BTC/USDT、ETH/USDT、BNB/USDT。任意受支持交易对可以打开。切换交易对、周期、主题时数据对应，断线显示最近快照与更新时间。 |
| 二 · 合约、期权与专业看盘 | U 本位和币本位永续与交割合约，标记价、指数价、资金费率、结算时间、未平仓量及多空统计。期权按标的和到期日展示行权价、看涨看跌报价、隐含波动率及可取得的 Greeks。扩充深度图、技术指标和价格提醒。 | 各市场分别验证目录、详情、刷新和断线。独立标注标记价、指数价和成交价。提醒仅在行情新鲜且页面运行时对同一次阈值跨越提示一次。受限市场显示说明和原站入口。 |
| 三 · 其他市场与站内内容 | Alpha、股票及股票期权、理财目录和可读的收益信息、币种资料、市场分类、公告、上新和下架。跟单、广场、活动、法币和 C2C 挂牌按官方可读字段接入。 | 每项记录官方来源、所需授权与实际验证结果。缺少稳定接口的个性化内容、活动资格和官网榜单指向对应原站。 |
| 四 · 本机个人账户 | 资产、余额、持仓、未完成订单、历史订单与成交、充提和划转记录。按实际只读权限扩展杠杆、合约、期权、理财、质押、借贷、兑换、C2C 和跟单历史。经授权后接官方公告流。 | 对同账户逐产品抽样对账，注明历史查询范围、数据时间和估值口径。空数据、无权限、产品未开通和历史截断分别显示。 |
| 五 · 全站覆盖核对 | 对照币安中文站导航及 API 产品目录补齐显示字段。金融页提供覆盖清单。 | 每项记录站内公开、站内只读、当前不可达或原站查看，以及来源、最近验证日期和对应页面。真实数据验收与模拟测试分别记录。 |

[合约行情](https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/rest-api/market-data) · [期权行情](https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-options/api/rest-api/market-data) · [股票行情](https://developers.binance.com/en/docs/catalog/advanced-trading-stocks-trading/api/rest-api/market-data) · [账户快照](https://developers.binance.com/en/docs/catalog/core-trading-wallet/api/rest-api/account)

## 3. 实现规格

- `/finance/` 为概览，`/finance/market/<market>/<symbol>/` 为详情，`/finance/services/` 为产品和覆盖清单，`/finance/account/` 为本机账户。模块停用后页面与接口同时关闭。桌面主图区旁显示盘口和成交，手机用标签切换。自选和图表偏好保存在当前浏览器。
- K 线周期为 `1m`、`5m`、`15m`、`1h`、`4h`、`1d`，默认 `15m`。本地打包 Apache 2.0 许可的 Lightweight Charts v5.3.0，保留许可证和署名。图表库绘制 PersonalOS 传入的币安数据，无需 TradingView 账户或订阅。功能图标沿用 Lucide。[图表库版本](https://github.com/tradingview/lightweight-charts/releases/tag/v5.3.0) · [产品说明](https://tradingview.github.io/lightweight-charts/docs/product-comparison)
- `/finance/api/v1/markets/` 返回目录和行情快照，`/finance/api/v1/market/<market>/<symbol>/` 返回详情。首屏加载 300 根 K 线、20 档盘口和 50 笔成交。只接受已知市场、交易对和周期，分别返回来源、数据时间、状态，价格与数量保留十进制字符串。
- Django 使用固定的官方 REST 地址。现货使用 `exchangeInfo`、`ticker/24hr`、`klines`、`depth`、`trades`。浏览器直连 `data-stream.binance.vision`，每个可见金融页复用一条连接。概览订阅当前可见交易对，详情订阅所选交易对。切换时撤销旧订阅，忽略旧交易对或周期的迟到数据。
- 首版盘口使用 20 档完整推送。专业深度图使用 REST 快照和增量序号合并，序号断开后重新取快照。K 线按交易对、周期和开盘时间更新。成交按交易对及成交 ID 去重。[盘口同步规则](https://developers.binance.com/en/docs/products/spot/web-socket-streams#how-to-manage-a-local-order-book-correctly)
- 重连间隔按 1、2、4、8、16、30 秒加抖动。恢复时补快照。断线可见页每 15 秒取快照，隐藏超过 30 秒时关闭连接并暂停请求。目录缓存 10 分钟，快照缓存 5 秒，同键请求合并。429 遵守 `Retry-After`，451 显示不可达，超时保留最近数据并标为过期。逐笔数据不写入现有 SQLite。
- 账户仅 Windows 日常版、本机回环、已登录超级管理员可用。通过本机管理命令输入密钥，保存在 Windows 凭据管理器。验证 `enableReading` 和写权限状态，只签名登记的读查询。账户响应使用 `Cache-Control: no-store`。密钥及个人数据不进入同步、Git、前端持久化或日志。资产可见时每 30 秒刷新，历史按产品、交易对和日期分页。[密钥权限](https://developers.binance.com/en/docs/catalog/core-trading-wallet/api/rest-api/account)

## 4. 验收与发布

- 自动测试覆盖价格精度、行情口径、成交去重、盘口顺序、K 线更新、切换后的旧消息、断线、限流、HTTP 451、TLS 错误及缺失字段。账户测试覆盖权限、只读密钥、响应缓存及凭据隔离。
- Chrome 从工作台、侧栏与直链验证，覆盖 320、390、1024、1440 px、浅暗主题、图表交互、键盘和自选。现货实时链路至少验证 15 分钟并主动断网恢复。其他市场按相同产品、周期和口径对照币安。
- 每阶段按仓库规定发布稳定标签与 Release，先在隔离环境验证。日常版由用户选择时间启动。全案依据覆盖清单验收，每项显示标注真实来源、验证状态及替代入口。

## 5. v0.1.25 落地范围

| 功能 | 当前结果 |
| --- | --- |
| 现货 | 上线市场搜索、自选、排序、K 线和成交量、盘口、逐笔成交、累计深度及页面内价格提醒。 |
| Alpha | 接入代币和交易对目录、行情快照、K 线、盘口、聚合成交及币安提供的代币指标。 |
| U 本位、币本位、期权 | 提供市场入口和官方 REST 读取路径。本机验收环境收到 HTTP 451。页面显示访问状态，可从覆盖清单打开原站。尚未验收真实衍生品数据和实时流。 |
| 本机账户 | 提供余额和 USDT 估值、现货挂单、订单、成交、充提、划转、合约持仓、杠杆、理财持仓、C2C 和兑换历史的只读查询。真实账户需本机配置只读密钥，且对应 API 域名须可访问。 |
| 其他内容 | 股票、公告、广场、跟单、Web3 钱包和机构等保留原站入口。原方案的后续接入和全站验收按覆盖清单继续推进。 |

本机账户配置使用 Windows 交互终端。密钥经官方权限接口验证后才保存。主 API 返回 HTTP 451 时，金融页仍可使用已验证的公开行情入口。

```powershell
conda activate PersonalOS
$env:PERSONALOS_PROFILE = 'local'
python manage.py finance_credentials set
```

同一命令使用 `check` 检查已存密钥，使用 `remove` 删除。账户权限、历史范围和部分产品开通条件以币安实际返回为准。
