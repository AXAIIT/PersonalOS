# PersonalOS

PersonalOS 是 Windows 本地个人网站。你可以匿名浏览菜谱、Skills管理、项目计划、第二大脑、网站收藏、论文和公开文档，或登录后台编辑、上传附件、预览、发布和恢复历史版本。金融模块把市场目录和看盘合在同一页，提供币安与欧易原站入口。投资策略目录为每篇文章提供独立入口，首篇定投文章附七指数回测和交互图表。[个人网站方案](./PersonalOS_个人网站方案.md) · [金融模块实施方案](./PersonalOS_金融模块实施方案.md)

### 正文编辑与交互组件

在后台打开文章编辑。「左右对照」宽屏下双向滚动：滚动正文或右侧预览，对侧按同一个正文块和块内进度跟随；窄屏仍上下排列。选中内置策略组件后，可从属性表单切到「编辑源码（JSON）」，修改标题、来源和组件参数，点击「应用源码」即预览。源码是白名单参数，不运行任意 JavaScript/HTML；未应用或校验失败不会写入草稿。

正文工具栏可添加表格、任务清单、删除线、分隔线及二至六级标题；任务框可点击或用快捷键切换，表格可增删行列。用「导入 Markdown」把文本插入光标处或替换所选段落，可一次撤销；围栏保留语言标记，外链图片只保留说明文字。语法和交互参考 [GFM](https://github.github.com/gfm/)、[Milkdown](https://github.com/Milkdown/milkdown) 和 [Vditor](https://github.com/Vanessa219/vditor)，现有正文存储、附件权限和草稿发布流程不变。含新增格式的稿件同步前，配对双方都应升级；旧端会拒绝这类稿件，而不是把格式静默剥掉。

## 项目计划与第二大脑

在前台侧栏或工作台打开「项目计划」「第二大脑」。管理员从栏目页点「新建计划」「新建笔记」，或在后台内容管理进入对应列表。两栏使用同一套富文本草稿、预览与发布流程，分类和搜索相互独立。草稿不出现在公开页；只有明确发布的内容及其附件才会对访客可见。

## 菜谱、餐单与采购

- 菜谱页可以按菜名模糊搜索，也可以按分类、标签和手头食材筛选。详情支持份量换算、食材勾选和逐步做饭，计时保存在当前浏览器标签页的会话中。
- 后台支持手填菜谱，或从公开 HTTPS 网页导入 Recipe 结构化数据。新建、补全配方、上传封面、预览发布和验收按 [菜谱补录流程](./PersonalOS_菜谱补录流程.md) 操作。
- 管理员登录后，可在前台「菜谱 → 餐单 / 采购清单」排餐和采购，菜谱编辑和发布在后台完成。采购页支持按日期范围生成和删除清单。还可从餐单生成当天或本餐的清单，从排餐历史查看已归档清单。自动清单按份量汇总食材，默认跳过佐料和厨房用水。预览时勾选「包含佐料」可加入本次菜谱用到的佐料。
- 测试同步站默认允许新版菜谱同步。正式配对环境先升级目标站和所有客户端，再在目标站启动环境设置 `PERSONALOS_RECIPE_SYNC_WRITES=1`。升级前备份两端的数据目录。上线时可在 `peer-local` 配置下通过 `PERSONALOS_HTTPS_HOST` 指定域名，由同机 HTTPS 反向代理转发到 Waitress 回环端口，并转发可信的 HTTPS 协议头。确认持久存储、登录和同步正常后再用手机验收。

### 论文

[论文模块](./PersonalOS_论文模块首版方案.md)支持按会刊、时间、方向浏览和全文检索。管理员可直接填写书目，或用 DOI、arXiv 编号补全后保存草稿。启动时，四篇示例只进入测试版。通过 PaperNotes 导入的书目保存在执行导入的实例中。[论文模块验收报告](./PersonalOS_论文模块验收报告.md)

PaperNotes 批量收录使用该站搜索索引、站点地图和各会刊目录页的本地快照。将它们保存为同一目录下的 \`search_index.json\`、\`sitemap.xml\` 和 \`<会刊><年份>.html\`。若站点地图有搜索索引中缺少的论文，也可在同一目录保存其公开详情为 \`missing-*.html\`。运行以下命令先试算，再确认写入。已配对客户端以 \`--drafts\` 导入，在目标站完成发布。[PaperNotes](https://papernotes.org/) · [搜索索引](https://papernotes.org/search/search_index.json) · [站点地图](https://papernotes.org/sitemap.xml)

\`\`\`powershell
$env:PERSONALOS_PROFILE = 'local'
conda run -n PersonalOS --no-capture-output python -s manage.py import_papernotes '<快照目录>'
conda run -n PersonalOS --no-capture-output python -s manage.py import_papernotes '<快照目录>' --apply
\`\`\`

已发表的 PaperNotes 书目可补入独立的阅读解读。下载 PaperNotes 某个**固定提交**的源码 ZIP。可选的 `--html-cache` 读取来自中文站的公开详情页快照，每个文件命名为其规范网址的 SHA-256 加 `.html`。导入核对标题与来源，支持重复执行。解读随目标实例的资料备份，其他部署实例可以从同一快照导入。页面保留作者、来源和相同的非商业共享许可，第三方图片保留来源链接。[PaperNotes 源码](https://github.com/zhaoyang97/Paper-Notes) · [许可证](https://github.com/zhaoyang97/Paper-Notes/blob/main/LICENSE)

```powershell
$env:PERSONALOS_PROFILE = 'local'
conda run -n PersonalOS --no-capture-output python -s manage.py import_papernotes_guides '<源码 ZIP>' --year 2026
conda run -n PersonalOS --no-capture-output python -s manage.py import_papernotes_guides '<源码 ZIP>' --year 2026 --apply
```

若 PaperNotes 现行网页版比固定源码快照更新，可运行 `python manage.py backfill_papernotes_guides --year 2026 --report <核查结果.json>`，核对仍缺解读的已发布书目。在目标实例加 `--apply` 后，命令按源站抓取间隔获取正文，并核验规范地址、标题和章节。遇到暂时断线或服务不可用时按退避间隔和源站 `Retry-After` 重试，未取到的临时故障条目最多再排两轮。写入逐篇生效，重跑跳过已入库正文，逐篇结果保存在报告同名的 `.jsonl` 文件。

可在 PersonalOS 环境中运行 `./scripts/watch_papernotes.ps1`。脚本每 3 分钟从数据库核对有效、缺失及结构异常的解读数，补录进程退出且仍有缺项时会尝试恢复。状态和日志位于 `data/PersonalOS/papernotes-audit/watch-local-2026`。使用 `-CheckOnly` 可单独检查覆盖率和 SQLite 完整性。全部入库后脚本再次检查数据库并写入完成状态，连续多次恢复无进展则记录待复核。

### 知识

「知识」在侧栏与「工作台」同级，与「第二大脑」分开。打开 `/knowledge/` 浏览和搜索发布内容；登录后台可新建知识条目、分类、保存草稿、预览与发布。开始使用新类别同步前，先把参与同步的两个实例升级到同一版本。

### 金融：原市场历史与在线报价

金融的「币安」保留原有看盘入口和地址。「加密货币（现货）」默认打开 1 日 K 线，可以手动切换到小时或分钟；「市场」是独立的空白子页。

在「金融 → 币安 → 传统金融」可先选「美股 / 港股」，再选「股票 / ETF」。美股股票和 ETF 的列表及右侧预览显示「代码（中文名）」，不以英文全称或简称补位。已核对的中文名优先；可明确翻译的名称作为中文参考译名，详情注明，并保留完整英文名称。无法可靠命名时保留代码；搜索仍支持代码、全称、简称和当前中文名。 [中文名称来源与覆盖说明](./docs/finance-us-chinese-names.md)。港股、现货、投资策略、模拟交易入口不变。

行情列表在表头直接切换名称、最新价格、涨跌幅和成交额排序，不再占用筛选行。一个可用表头连续点击可切换两个方向和默认排序。传统金融的档案仅提供股数时，仍标明「股」，不把它作为成交额排序。[币安默认顺序的核对范围](./docs/finance-binance-default-order.md)。

选中标的后，先读 `tradfi-original.sqlite3`。它是导入时的历史快照，不会自动更新。本机配置 Alpaca 后，直连回环地址看盘无需登录后台。上笔成交按当前选中及可见标的批量查询，日内 K 线只读取当前标的和周期；切到后台时暂停。请勿把凭据写进代码、启动脚本、浏览器或 Git。

| 市场 | 可选来源 | 时效与限制 |
|---|---|---|
| 美股原股、ETF | [Alpaca Basic](https://docs.alpaca.markets/us/docs/about-market-data-api)，配置 `APCA_API_KEY_ID`、`APCA_API_SECRET_KEY` | IEX 的上笔成交和原始分钟／小时 K 线，不是全市场行情；日线继续使用归档或已完成交易日的 SIP 拆股调整日线，两种口径不拼接。 |
| 港股原股、ETF | [Alpaca HKEX](https://docs.alpaca.markets/us/reference/stockv3latesttrades)，同一组密钥有对应订阅后设置 `ALPACA_HK_LIVE=1` | 原市场上笔成交；美股 Basic 不保证港股权限。无权限时不改用推算价，原日终和本地档案不变。 |
| 已归档的 KOSPI 股票（旧详情链接） | [韩国金融委员会 / data.go.kr 的股票日线](https://www.data.go.kr/data/15094808/openapi.do)，申请对应服务后配置 `KOREA_DATA_SERVICE_KEY`（未 URL 编码的原始值） | 下一交易日韩国时间 13:00 后发布，仅原始日线，非实时。显示时注明来源，仅限本机个人非商业用途；不对外服务、不再分发。 |
| KRX ETF 069500（KODEX 200，旧详情链接） | [韩国金融委员会 / data.go.kr 的 ETF 日线](https://www.data.go.kr/data/15094806/openapi.do)，单独申请该服务，配置 `KOREA_ETF_DATA_SERVICE_KEY` | 下一交易日韩国时间 13:00 后发布；用场内成交价，不用净值或标的指数。仅本机管理员原样查看，不聚合、不导出或再分发。 |
| 其他受支持标的 / 备用 | [Twelve Data](https://twelvedata.com/docs/market-data/quote)，配置 `TWELVE_DATA_API_KEY` | 取决于交易所和套餐；美股部分场所，不能视为全市场。 |

Windows 本机可用 `.\启动PersonalOS.cmd -SaveAlpaca` 隐藏输入一次，将密钥存入当前 Windows 用户的凭据管理器。之后正常双击正式版或测试版启动器即可，同一 Windows 用户的配置不随标签变更。只想临时用则加 `-Alpaca`，不保存。详见[配置与排查](./docs/finance-tradfi-live.md#正式版只有归档价时)。

在同一个 PowerShell 窗口安全输入凭据和启动，示例（按需选择来源；仅当前窗口及启动的服务继承）：

```powershell
$env:APCA_API_KEY_ID = Read-Host 'Alpaca API key ID'
$env:APCA_API_SECRET_KEY = Read-Host 'Alpaca API secret key' -MaskInput
# 仅当此账户有 Alpaca HKEX 对应订阅时取消注释：
# $env:ALPACA_HK_LIVE = '1'
# 若已开通韩国官方股票日线，在此窗口单独设置：
# $env:KOREA_DATA_SERVICE_KEY = Read-Host 'Korea data.go.kr stock service key' -MaskInput
# 069500 需要另行开通 ETF 服务（填未 URL 编码的原始密钥）：
# $env:KOREA_ETF_DATA_SERVICE_KEY = Read-Host 'Korea data.go.kr ETF service key' -MaskInput
.\启动测试版.cmd
```

若 Windows PowerShell 不支持 `-MaskInput`，使用 PowerShell 7 运行上面的命令。Alpaca 看盘不需要后台登录；后台管理仍需登录。只在非同步本机实例直接访问回环地址，拒绝常见代理头，但无法识别去掉全部代理标识的转发。不要代理、映射或公开启用了密钥的实例，也不要导出行情给第三方。打开 `http://127.0.0.1:8781/finance/?market=tradfi`，选择标的。

**日线覆盖与补缺试点（AAPL、QQQ，以及可从旧详情链接打开的 005930、069500）：** 展开「日线覆盖」可看来源、截至哪天、连续覆盖到哪天、待核日期，以及已收盘但未到发布时间的日期。只核对经复核日历内最近 90 个自然日；试点日历覆盖 Nasdaq 2025–2027、KRX 2026 至 2027-01-04。超出明确显示「日历待核」，不按周一到周五猜缺口。未核实的个券停牌保留待核，不补虚假 K 线。

本地归档与在线原市场、币种和复权口径相容，且不少于 5 个重叠交易日的开高低收均吻合，才在图上补中间缺口和最新日线。口径未知或不一致时，点「查看独立在线日线」单独看数据，不与归档拼接。最多只查所选标的；原始 SQLite 不改写，在线日线仅用于本机展示和内存缓存，不写成永久档案。无授权或不可用时保留历史。美股选分钟或小时会单独看 IEX 数据；缺档或休市时不制造 K 线。

### 本机正式版和开发副本：传统金融目录文件

解压目录中的两份 JSON 到项目内的 `data/PersonalOS/data`。正式本机版和本地开发副本启动时都会读取，不必移到 `test`，不需要额外环境变量或 API Key。数据库与已核验图标仍按实例隔离。目录文件不随 Git 或 Release，也不进入同步。保存到 Windows 凭据管理器的 Alpaca 密钥可由同一用户的两个本机实例独立读取。开发副本：http://127.0.0.1:8781/finance/?market=tradfi，正式实例：http://127.0.0.1:8780/finance/?market=tradfi。

从已有快照升级时，只替换新版本单独提供的同名市场文件，不需要重装其他市场或清空数据库。

目录只说明币安匿名公开页面有这个代码，不代表中国大陆、美国或任何账号能交易。港股以币安市场的两组选项为准，包括其 ETF 栏中列出的部分杠杆或反向产品；单个标的可能停牌或无报价。美股以币安代码与可确认原市场身份的股票/ETF 交集为准。见[币安美股条款](https://www.binance.com/en/about-legal/terms-securities-trading)及[港股条款](https://www.binance.com/en/about-legal/terms-securities-trading-hk)。

新加入且没有本地历史的股票/ETF，可按需读取有授权来源的最近最多 300 根已完成日 K 线。美股直连本机的访客可用已配置的 Alpaca SIP 历史；港股已配置且覆盖标的的 Twelve Data 仍仅本机管理员可用。周、月、季从日线聚合；没有授权、没有结果或代码/市场/币种不符，不补假数据。不会下载全市场、不写回本地档案；上笔成交与分钟线、日线分开。港股 ETF 等品种是否有行情由套餐和提供方决定。

### 传统金融原版图标与本机日线补档

管理员可核验并离线导入原图，按已授权行情来源补充独立的完成日线。原归档不覆盖；缺图、缺行情不作假。参照[正式本机操作说明](./docs/finance-local-completion.md)。

### 币安传统金融名录对账

「金融 → 币安 → 传统金融」的直接股票和 ETF 条目只收录有币安直接股票产品上架证据、且能匹配原市场身份的证券；币安代币化股票、永续合约及单纯的交易所上市记录不作为准入依据。目录基于已核实公告和快照，不是币安按账户或地区实时提供的可交易清单。已有历史档案不会被删除，原市场报价仍按原有数据源读取；目录可用不代表该标的已有 K 线。查看[目录证据与对账方法](./docs/finance-binance-catalog.md)。

股票和 ETF 优先显示已核验原图，缺失时可用同一标的的旧图标映射；旧图标不是已核验原图，没有映射时仍留占位。已核实的原图可[一键安装并按分栏核对覆盖](./docs/finance-logo-coverage.md)。离线维护见[图标审核及个人实例导入](./docs/finance-original-logos.md)。

## 一键启动

需要 Windows x64、Git 和 Miniforge 或其他 Conda 发行版。双击启动脚本，首次启动会按需要创建名为 `PersonalOS` 的 Conda 环境、安装锁定依赖、初始化 SQLite 和创建管理员。网站只监听本机回环地址。已有环境和依赖时可以离线启动。

| 入口 | 地址 | 使用方式 |
|---|---|---|
| [启动PersonalOS.cmd](./启动PersonalOS.cmd) | http://127.0.0.1:8780/ | 日常部署版。从最新的本地稳定标签启动，安装副本置于 `data/PersonalOS/releases`。 |
| [启动测试版.cmd](./启动测试版.cmd) | http://127.0.0.1:8781/ | 运行当前工作目录中的代码，首次启动复制正式版资料。依赖一致时使用与正式版相同的 `PersonalOS` 解释器。 |
| [启动测试同步站.cmd](./启动测试同步站.cmd) | http://127.0.0.1:8783/ | 为开发副本开启独立的回环同步站，并自动配对。可用它验证两端同步。 |

PersonalOS 的用户数据、缓存、历史行情、附件、数据库、发布副本、备份和维护日志统一保存在项目内的 `data/PersonalOS/`，并已加入 Git 忽略规则。各环境的数据库、附件和本地配置分别位于 `data/PersonalOS/data/<环境>`；管理员为 `admin`，随机生成的初始密码见对应目录的 `首次登录.txt`。每个旧环境第一次通过项目启动器启动时，会先安全停掉该环境的旧服务、同步最后变更，再从项目目录启动；旧目录保留为回退副本。

本地 K 线保存在各环境的 `binance-candles.sqlite3`，传统金融原市场档案保存在 `tradfi-original.sqlite3`。页面请求优先使用本地历史数据，在线请求仅补缺口或获取最新报价。币安行情、在线报价和目录接口已有带有效期和容量限制的内存缓存；页面实时价格快照不作为完成日线归档，以免重启后误用旧价格。详见[本地数据与缓存布局](./docs/local-data-layout.md)。

币安现货完整历史 K 线按 UTC 日独立归档到 `binance-spot-candles.sqlite3`，包括成交额、成交笔数和主动买入量。可以通过 `manage.py backfill_spot_klines --all --period 1m --workers 2` 从当前全部现货交易对的最早可查询日期开始下载，已校验日档可复用。完整历史规模很大，推荐在指定数据环境中低并行后台补录。详见[币安现货历史 K 线归档](./docs/finance-spot-archive.md)。

现货逐笔成交、盘口快照和增量盘口可以在本机实例后台持续归档，并在 `binance-spot-market.sqlite3` 中按成交 ID、盘口序列存储。实例级配置启用后自动重连、补录交易历史并保持分钟线增量维护，初始覆盖交易对可以自行选择。具体配置、核对和回放入口见[币安现货历史行情归档](./docs/finance-spot-archive.md)。

GitHub 克隆版以稳定标签确定日常部署版本，更新用 `git fetch --tags` 后再运行一键启动脚本。开发者可在 PowerShell 中为日常版指定一个已有提交或标签：

```powershell
.\启动PersonalOS.cmd -Revision v0.1.0
```

### 从正式版重建开发副本

用正式版的当前资料作为开发基线时，先停止 8781 开发副本，在项目根目录运行以下命令，然后重新启动开发副本。

```powershell
conda run -n PersonalOS python scripts/refresh_test_data.py
.\启动测试版.cmd
```

脚本以只读方式打开正式库，通过 SQLite 备份接口制作一致快照，复制附件并核对摘要。旧副本的数据、静态缓存和配置备份到 `data/PersonalOS/backups/test-before-refresh-*`。开发副本沿用正式版账号密码，启动时生成独立的会话密钥与静态资源。同步配置留在对应环境。

每项小功能先在 8781 开发和验收，再提交并发布稳定标签，最后从该标签重启 8780 正式版并复核入口。日常升级直接使用各自的启动脚本和原数据库。发现开发副本有独立修改时，重建脚本会停止。确需备份后重建时，可显式传入 `--replace-test-edits`。

## 编辑与同步

后台的文档、Skill、项目计划、第二大脑笔记、网站收藏笔记、菜谱小贴士和投资策略正文使用富文本编辑器。支持复制粘贴常用格式、编辑链接、撤销和重做。正文仍保存为服务端校验的 HTML，文件库附件仍通过文件编号引用。论文继续使用独立的结构化表单。

编辑表单顶部可选「所见即所得」「左右对照」和「纯预览」。宽屏对照时左侧写作、右侧实时显示正文，窄屏改为上下排列。模式由当前浏览器记住。

编辑正文时，格式工具栏会随页面滚动吸顶。在文字上右键，或按 `Shift+F10`，可使用标题、粗体、列表、链接等格式。

策略正文可整篇编辑，标题自由增删和调整顺序，目录摘要与导语可选填。新建文档或策略时可以直接写，也可以加载对应的写作模板。已有正文时，模板追加到文末，可一次撤销。内置策略的图表与试算器在编辑区可移动、移除和插回，在左右对照及纯预览中可直接操作。保存草稿后仍可通过「预览与发布」检查完整页面。

内置策略（定投、财富自由）可在「后台 → 投资策略 → 编辑 → 左右对照」中点击正文里的组件卡片，编辑其标题、来源名称及网址，并调整该组件支持的默认参数。右侧随编辑即时更新；保存草稿并通过「预览与发布」确认后才影响公开文章。来源网址仅作为引用，不会向外部网址加载数据或脚本；支持选择内置数据的组件可以切换内置系列。两端有配对同步时，先将两端升级到同一版本，再编辑并同步新组件属性。

### 富文本编辑器选型与构建

| GitHub 项目 | 架构与依赖 | PersonalOS 的取舍 |
|---|---|---|
| [ProseMirror](https://github.com/ProseMirror/prosemirror) | JavaScript 模块分开处理文档结构、编辑状态、事务和 DOM，由 schema 定义 HTML 导入和导出。 | 直接使用文档模型、事务、历史和剪贴板接口。补齐自带主题的工具栏、链接编辑、文件库适配和原生表单回退。 |
| [Tiptap](https://github.com/ueberdosis/tiptap) | 在 ProseMirror 上封装无预设界面的扩展和命令层，提供常用扩展及不同前端的接入。 | 复用声明式配置和统一命令的思路。当前支持的格式与 Django 流程由一套 schema 直接覆盖。 |
| [Lexical](https://github.com/meta/lexical) | JavaScript 核心以 EditorState 和节点为基础，提供 React 绑定及 HTML/JSON 转换能力。 | 借鉴状态和界面分工。采用它需要另写旧 HTML 与文件编号节点的转换。 |
| [Quill](https://github.com/slab/quill) | Parchment 对应文档与 DOM，Delta 表示文档及其变化，工具栏和粘贴可通过模块定制。 | 借鉴分组工具栏和粘贴时保留常用样式的交互。采用 Delta 会为现有 HTML 存储增加一层转换。 |

编辑器源码和依赖锁在 `frontend/rich-editor`。改动后重新构建并提交 `portal/static/desk/rich-editor*`，其中包含依赖许可。部署直接使用仓库里的静态文件，编辑器支持离线加载。

```powershell
npm ci --prefix frontend/rich-editor
npm run build --prefix frontend/rich-editor
```

### 草稿、发布与数据同步

保存草稿后打开“预览与发布”。公开页面使用同一详情模板。再次修改草稿后需重新预览确认。恢复旧版会创建草稿，访客继续看到原公开内容。同一附件仍有公开引用时，访客可继续下载；撤回最后一条引用后，匿名请求旧链接会被拒绝。

打开开发副本和测试同步站，可在 8781 和 8783 分别登录。同步每隔数秒运行，在“数据同步”页也可手动触发。关闭同步站后继续在开发副本编辑，再启动同步站即可观察补传；两端同时改一条时，可以查看本地稿和目标版本，保留任一版。选择本地稿会保留目标站当前公开内容，合并后的新稿可在后台再次编辑和发布。

当前版本提供本机回环同步演练。正式网络部署仍需独立的主机、HTTPS、存储配置和跨版本验证。本地跨版本同步遇到目标站不支持的字段或发布版本时，会保留修改并显示等待原因。

备份时先停止相应站点，再复制其整个数据目录。若恢复同步站的旧备份，先运行 `markrestored` 命令更新恢复标识，再启动同步站。客户端检测恢复后暂停推送，管理员从“数据同步”页查看并确认差异。

```powershell
$env:PERSONALOS_PROFILE = 'peer-test'
conda run -n PersonalOS python manage.py markrestored
Remove-Item Env:PERSONALOS_PROFILE
```

## 验证

```powershell
conda run -n PersonalOS python -I -m pip check
conda run -n PersonalOS python -s manage.py check
conda run -n PersonalOS python -s manage.py test portal
```
