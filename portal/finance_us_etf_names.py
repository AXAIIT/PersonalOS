"""Conservative local ETF reference translations, not official names.

Translate only a known product family with all qualifiers accounted for. Never
match on a ticker alone or silently drop unrecognised words. This module has
no access to the private roster, external services or price identifiers.
"""
import re
from functools import lru_cache


# Literal terms, not an issuer/name database. Keep brand spellings for which
# we have no unambiguous Chinese equivalent.
_BRAND = {
    "iShares": "安硕", "Invesco": "景顺", "Vanguard": "先锋领航", "Goldman Sachs": "高盛",
    "State Street SPDR": "道富SPDR", "State Street": "道富", "JPMorgan": "摩根大通",
    "Fidelity": "富达", "Schwab": "嘉信", "WisdomTree": "智慧树", "Franklin": "富兰克林",
    "American Century": "美国世纪", "Capital Group": "资本集团", "Northern Trust": "北方信托",
    "BNY Mellon": "纽约梅隆", "T. Rowe Price": "普信", "PIMCO": "品浩",
}
_KEEP = (
    "First Trust", "Global X", "VistaShares", "Guinness Atkinson", "VanEck", "Dimensional", "FT Vest", "Innovator", "Simplify",
    "KraneShares", "Roundhill", "Defiance", "ProShares", "ARK", "Amplify", "Avantis", "SPDR",
    "Xtrackers", "Sprott", "Nuveen", "Pacer", "NEOS", "Aptus", "Abacus", "AllianzIM", "TCW",
    "FIS", "ALPS", "PGIM", "BondBloxx", "Columbia", "Janus Henderson", "AB",
    "YieldMax", "Harbor", "John Hancock", "Calamos", "GMO", "NuShares", "Direxion", "Virtus",
)
_BRAND.update({brand: brand for brand in _KEEP})
_BRAND_RE = re.compile(r"(" + "|".join(map(re.escape, _BRAND)) + r") (.+)")
_MONTHS = "January February March April May June July August September October November December".split()
_MONTH = {name: f"{i}月" for i, name in enumerate(_MONTHS, 1)}
_MONTH.update({name[:3]: label for name, label in _MONTH.copy().items()})
_MONTH["Quarterly"] = "季度"


# Use only in explicit daily leverage families. Never treat Short Term,
# Ultra Short Duration, Long-Term etc. as a trading direction.
_DAILY = (
    re.compile(r"(?P<brand>Leverage Shares|GraniteShares|Tradr|(?:Roundhill )?T-REX|T-Rex) "
               r"(?P<n>1|1\.5|2|3)[xX] (?P<side>Long|Short|Inverse) (?P<target>.+) Daily(?: Target)? ETF"),
    re.compile(r"(?P<brand>Direxion) Daily (?P<target>.+) (?P<side>Bull|Bear) (?P<n>[123])[xX](?: ETF| Shrs)"),
    re.compile(r"(?P<brand>Defiance|Roundhill|Tuttle Capital) Daily(?: Target)? "
               r"(?P<n>[123])[xX] (?P<side>Long|Short|Inverse) (?P<target>.+) ETF"),
)
_TARGET = {
    "Apple": "苹果", "AAPL": "苹果", "AAL": "美国航空", "AAOI": "应用光电",
    "NVIDIA": "英伟达", "NVDA": "英伟达", "Tesla": "特斯拉", "TSLA": "特斯拉",
    "Microsoft": "微软", "MSFT": "微软", "Alphabet": "Alphabet", "AMZN": "亚马逊",
    "SK Hynix": "SK海力士", "Bitcoin": "比特币", "Ether": "以太币", "Gold": "黄金",
    "Gold Miners": "金矿股", "AI and Big Data": "人工智能与大数据", "Brazil": "巴西",
    "CSI 300 China A Share": "沪深300", "Healthcare": "医疗保健", "CSI China Internet Index": "中证中国互联网",
    "Aerospace & Defense": "航空航天与国防", "Regional Banks": "地区银行", "Real Estate": "房地产",
    "S&P Oil & Gas Exp. & Prod.": "标普油气勘探生产", "Industrials": "工业", "Energy": "能源",
    "Gold Miners Index": "金矿股指数", "Junior Gold Miners Index": "小型金矿股指数",
    "FTSE Europe": "富时欧洲", "NYSE FANG+": "纽交所FANG+", "S&P 500 High Beta": "标普500高贝塔",
    "MSCI India": "MSCI印度", "South Korea": "韩国", "S&P Biotech": "标普生物科技",
    "MSCI Mexico": "MSCI墨西哥", "Magnificent 7": "美股七巨头", "Magnificent Seven": "美股七巨头",
    "Homebuilders & Supplies": "住宅建筑与建材", "Pharmaceutical & Medical": "制药与医疗",
    "Retail": "零售", "Semiconductor": "半导体", "Semiconductors Top 5": "半导体前五",
    "S&P 500": "标普500", "Technology": "科技",
    "20+ Year Treasury": "20年以上美债", "7-10 Year Treasury": "7至10年期美债", "Transportation": "交通运输",
    "Uranium Industry": "铀产业", "Utilities": "公用事业", "Consumer Discretionary": "可选消费",
    "Dow Jones Internet": "道琼斯互联网", "FTSE China": "富时中国",
    "Robotics, Artificial Intelligence & Automation Index": "机器人、人工智能与自动化指数",
}


def _target(name):
    return _TARGET.get(name) or (name if re.fullmatch("[A-Z]{1,5}", name) else "")


# The fund names do not spell out the multiple. Only the combinations in
# the issuer's daily geared product guide may imply it. VIX products, for
# instance, have different goals despite carrying the same Ultra/Short prefix.
# https://www.proshares.com/globalassets/proshares/documents/resources/download-pdf.pdf
_PRO_BROAD = {"S&P500", "S&P 500", "QQQ", "Dow30", "MidCap400", "Russell2000"}
_PRO_INDEX = _PRO_BROAD | {"SmallCap600", "MSCI EAFE", "MSCI Emerging Markets", "FTSE China 50",
                          "Financials", "Real Estate", "7-10 Year Treasury", "20+ Year Treasury"}
_PRO_SECTORS = _PRO_INDEX | {
    "Nasdaq Biotechnology", "Technology", "Health Care", "Industrials", "Semiconductors",
    "Utilities", "FTSE Europe", "MSCI Brazil Capped", "MSCI Japan", "Bloomberg Crude Oil", "Bloomberg Natural Gas",
}
_PRO_DAILY = {
    "UltraPro Short": ("3倍做空", _PRO_BROAD | {"20+ Year Treasury"}),
    "UltraPro": ("3倍做多", _PRO_BROAD),
    "UltraShort": ("2倍做空", _PRO_SECTORS),
    "Ultra": ("2倍做多", _PRO_SECTORS),
    "Short": ("1倍做空", _PRO_INDEX),
}
_PRO_NAMES = {
    "S&P500": "标普500", "S&P 500": "标普500", "QQQ": "纳斯达克100", "Dow30": "道琼斯30",
    "MidCap400": "标普中盘400", "Russell2000": "罗素2000", "SmallCap600": "标普小盘600",
    "MSCI EAFE": "MSCI欧澳远东", "MSCI Emerging Markets": "MSCI新兴市场", "FTSE China 50": "富时中国50",
    "Financials": "金融", "Real Estate": "房地产", "7-10 Year Treasury": "7至10年期美债",
    "20+ Year Treasury": "20年以上美债", "Nasdaq Biotechnology": "纳斯达克生物科技",
    "Technology": "科技", "Health Care": "医疗保健", "Industrials": "工业", "Semiconductors": "半导体",
    "Utilities": "公用事业", "FTSE Europe": "富时欧洲", "MSCI Brazil Capped": "MSCI巴西权重上限",
    "MSCI Japan": "MSCI日本", "Bloomberg Crude Oil": "彭博原油", "Bloomberg Natural Gas": "彭博天然气",
}


# Translate whole, explicitly recognised phrases only. A longest-match scan
# keeps qualifiers such as ex-US, hedged, sector, strategy and date intact.
_TERMS = {
    "U.S.": "美国", "U.S": "美国", "US": "美国", "USA": "美国", "Intl": "国际",
    "Global": "全球", "World": "世界", "International": "国际", "Total": "全市场", "Total World": "全球综合", "Total International": "国际综合", "Total Stock Market": "全股市",
    "Developed": "发达市场", "Developed Markets": "发达市场", "Emerging Markets": "新兴市场",
    "EM": "新兴市场", "Emerging": "新兴", "ex-U.S.": "除美国", "ex U.S.": "除美国",
    "ex-US": "除美国", "ex US": "除美国", "ex China": "除中国", "Ex-Japan": "除日本",
    "All Country Asia ex Japan": "亚洲除日本", "Eurozone": "欧元区", "Asia Pacific": "亚太",
    "U.S. Government": "美国政府债", "U.S. Government Bond": "美国政府债",
    "United Kingdom": "英国", "Pacific": "太平洋", "Asia": "亚洲", "Europe": "欧洲",
    "Latin America": "拉美", "North America": "北美", "North American": "北美",
    "India": "印度", "China": "中国", "China A": "中国A股", "Hong Kong": "香港",
    "Taiwan": "台湾", "Japan": "日本", "South Korea": "韩国", "Canada": "加拿大",
    "Germany": "德国", "Brazil": "巴西", "Australia": "澳大利亚", "Sweden": "瑞典",
    "Israel": "以色列", "Italy": "意大利", "Mexico": "墨西哥", "Singapore": "新加坡",
    "Belgium": "比利时", "Switzerland": "瑞士", "Spain": "西班牙", "France": "法国",
    "South Africa": "南非", "Saudi Arabia": "沙特", "Netherlands": "荷兰", "Norway": "挪威",
    "Poland": "波兰", "Peru": "秘鲁", "Chile": "智利", "Malaysia": "马来西亚",
    "New Zealand": "新西兰", "Philippines": "菲律宾", "Austria": "奥地利", "Indonesia": "印尼",
    "California": "加州", "New York": "纽约州", "National": "全国",
    "MSCI": "MSCI", "ACWI": "全球指数", "EAFE": "欧澳远东", "FTSE": "富时",
    "S&P": "标普", "NASDAQ": "纳斯达克", "Nasdaq": "纳斯达克", "Nasdaq-100": "纳斯达克100",
    "Russell": "罗素", "Morningstar": "晨星", "Dow Jones": "道琼斯", "Bloomberg": "彭博",
    "Dow Jones Industrial Average": "道琼斯工业平均", "Select Sector SPDR": "精选行业SPDR",
    "Index": "指数", "Index Fund": "指数", "Fund": "基金", "Portfolio": "组合",
    "Core": "核心", "Core Plus": "核心增强", "Select": "精选", "Premium Income": "增强收益",
    "Value": "价值", "Growth": "成长", "Pure": "纯", "Momentum": "动量", "Quality": "质量",
    "High Beta": "高贝塔", "Min Vol": "最低波动", "Minimum Volatility": "最低波动",
    "Low Volatility": "低波动", "Equal Weight": "等权", "Equal Weighted": "等权",
    "High Dividend": "高股息", "Dividend": "股息", "Dividend Aristocrats": "股息贵族",
    "High Yield Income": "高收益策略", "Income": "收益", "High Income": "高收益", "Total Return": "总回报", "Active": "主动",
    "Factor": "因子", "Multifactor": "多因子", "Multisector": "多行业", "Alternative": "另类",
    "Small Cap": "小盘", "Small-Cap": "小盘", "SmallCap": "小盘", "Midcap": "中盘",
    "Mid-Cap": "中盘", "Mid Cap": "中盘", "MidCap": "中盘", "MIDCAP": "中盘",
    "Large Cap": "大盘", "Large-Cap": "大盘", "Mega Cap": "超大盘", "Microcap": "微盘",
    "Equity": "股票", "Equities": "股票", "Stock": "股票", "Stock Market": "股市",
    "Sector": "行业", "Tactical": "战术", "Strategy": "策略", "Strategic": "战略",
    "Allocation": "配置", "Balanced": "均衡", "Conservative": "保守", "Moderate": "适度",
    "Fixed Income": "固定收益", "Duration": "久期", "Extended Duration": "超长久期",
    "Ultra Short Duration": "超短久期", "Short Duration": "短久期", "Ultra Short Term": "超短期",
    "Short Term": "短期", "Short-Term": "短期", "Long-Term": "长期", "Long Term": "长期",
    "Intermediate-Term": "中期", "Intermediate Term": "中期", "Intermediate": "中期",
    "Tax-Exempt": "免税", "Tax Free": "免税", "Taxable": "应税", "High Yield": "高收益",
    "Investment Grade": "投资级", "Preferred": "优先股", "Senior Loan": "高级贷款",
    "Floating Rate": "浮息", "Variable Rate": "浮息", "Convertible Bond": "可转债",
    "Muni": "市政债", "Muni Bond": "市政债", "Municipal": "市政债", "Municipal Bond": "市政债", "Aggregate": "综合", "Government": "政府",
    "Government Bond": "政府债", "Corporate Bond": "公司债", "Treasury Bill": "国库券",
    "Treasury": "国债", "Treasury Bond": "国债", "Bond": "债券", "Money Market": "货币市场",
    "CLO": "贷款抵押债券", "AAA": "AAA级", "USD": "美元", "Euro": "欧元",
    "Currency Hedged": "汇率对冲", "USD Hedged": "美元对冲", "Interest Rate Hedged": "利率对冲",
    "Inflation-Protected": "抗通胀", "TIPS": "通胀保值国债", "TIPS Bond": "通胀保值国债", "Green Bond": "绿色债券",
    "Clean Energy": "清洁能源", "Natural Resources": "自然资源", "Physical Gold": "实物黄金",
    "Gold": "黄金", "Silver": "白银", "Gold Miners": "金矿股", "Junior Gold Miners": "小型金矿股",
    "Bitcoin": "比特币", "Ethereum": "以太坊", "Ether": "以太币", "Blockchain": "区块链",
    "Energy": "能源", "Industrials": "工业", "Industrial": "工业", "Utilities": "公用事业",
    "Real Estate": "房地产", "Real Assets": "实物资产", "Infrastructure": "基础设施",
    "Tech": "科技", "Technology": "科技", "Biotechnology": "生物科技", "Biotech": "生物科技",
    "Pharmaceutical": "制药", "Pharmaceuticals": "制药", "Information Technology": "信息技术",
    "Healthcare": "医疗保健", "Health Care": "医疗保健", "Medical Devices": "医疗器械",
    "Software": "软件", "Cybersecurity": "网络安全", "Financial": "金融", "Financials": "金融",
    "Regional Banks": "地区银行", "Regional Banking": "地区银行", "Bank": "银行", "Banks": "银行",
    "Insurance": "保险", "Consumer Staples": "必需消费", "Consumer Discretionary": "可选消费",
    "Semiconductor": "半导体", "Semiconductors": "半导体", "Internet": "互联网",
    "Transportation": "交通运输", "Telecom": "电信", "Communication Services": "通信服务",
    "Materials": "材料", "Services": "服务", "Aerospace & Defense": "航空航天与国防",
    "Retail": "零售", "Covered Call": "备兑看涨期权", "Autocallable": "自动赎回",
    "FCF": "自由现金流", "Leaders": "龙头", "Managed Futures": "管理期货", "REIT": "房地产信托",
    "Buffer": "缓冲", "Laddered": "阶梯式", "Power Buffer": "强化缓冲", "Deep Buffer": "深度缓冲",
    "Dual Directional": "双向", "Max Buffer": "最大缓冲", "Ultra Buffer": "超强缓冲",
    "Growth-100": "成长100", "Quarterly": "季度", "Managed": "管理型",
    "ESG": "ESG", "ESG Aware": "ESG关注", "ESG Advanced": "ESG进阶",
    "Muni Income": "市政债收益", "Municipal Green Bond": "市政绿色债券",
    "Agency Bond": "机构债", "CMBS": "商业抵押贷款证券", "Staked Ethereum Trust": "质押以太坊信托",
    "Ethereum Trust": "以太坊信托", "Bitcoin Trust": "比特币信托", "Asia / Pacific": "亚太",
    "Future AI": "未来人工智能", "A.I.": "人工智能", "Innovation": "创新", "Flexible": "灵活",
    "Yield Optimized": "收益优化", "CMBS Bond": "商业抵押贷款证券", "Country Rotation": "国家轮动",
    "Low Carbon Optimized": "低碳优化", "Universal": "全市场", "Fallen Angels": "堕落天使债",
    "GARP": "合理估值成长", "Corp Bond": "公司债", "GNMA Bond": "吉利美债券", "Alternatives": "另类资产",
    "Energy Storage": "储能", "Copper and Metals Mining": "铜与金属采矿", "Defense": "国防",
    "Digital": "数字", "Expanded": "扩展", "AlphaDEX": "AlphaDEX", "Ex-US": "除美国", "DJ": "道琼斯",
    "Target 15 ACKtivist Distribution": "ACKtivist目标15分配策略", "Dividend Builder": "股息积累",
    "Water": "水资源", "Commodity": "商品", "Commodity Index": "商品指数", "Low Duration": "低久期",
    "BB Rated": "BB级", "BBB Rated": "BBB级", "B-Rated": "B级", "BB-Rated": "BB级",
    "Mortgage-Backed Securities": "抵押贷款支持证券", "Capital Securities": "资本证券",
    "Multi-Factor": "多因子", "RAFI": "RAFI", "LifePath Retirement": "LifePath退休",
    "Uncapped": "无上限", "Enhance": "增强", "Accelerated": "加速", "Floor": "下限",
    "Buffer & Digital Return": "缓冲与数字型回报", "Buffer & Premium Income": "缓冲与增强收益",
    "Yield Enhanced": "收益增强", "Dynamic": "动态", "LargeCap": "大盘", "Emerging Market": "新兴市场",
    "Local Debt": "本币债", "Hedged": "对冲", "Earnings": "盈利", "Private Credit": "私人信贷",
    "Target Income": "目标收益", "Dividend Achievers": "股息成就者", "Rising": "递增",
    "Collared Investment Opportunity": "领口策略投资机会", "Barrier": "障碍", "Resilient": "韧性",
    "Drawdown Managed": "回撤管理", "Defensive": "防御", "Rotation": "轮动", "Africa": "非洲",
    "Buffered": "缓冲型", "Plus": "增强", "Broad Market": "宽基", "Multi-Asset": "多资产",
    "Total Bond Market": "全债市场", "Financial Services": "金融服务", "Health Care Equipment": "医疗设备",
    "J.P. Morgan": "摩根大通", "ICE": "洲际交易所", "Railroad": "铁路", "Telecommunications": "电信",
    "Broad": "宽基", "Mega-Cap": "超大盘", "Limited Duration": "有限久期", "Opportunities": "机会",
    "Enhanced": "增强", "Intermediate-Core": "中期核心", "Sector Rotation": "行业轮动",
    "Focused": "聚焦", "Concentrated": "集中", "Fixed-Income": "固定收益",
    "Systematic": "系统化", "Convertible": "可转换", "Preferred Securities": "优先证券",
    "Long Duration": "长久期", "Short Maturity": "短期限", "Intermediate Duration": "中等久期",
    "Ultra-Short Term": "超短期", "Local Currency": "本币",
    "Oil & Gas Exploration & Production": "油气勘探生产", "Oil & Gas": "石油与天然气",
    "Metals & Mining": "金属与采矿", "Homebuilders": "住宅建筑", "Oil Equipment & Services": "油气设备与服务",
    "100 Buffer": "100缓冲", "5 Buffer": "5缓冲", "9 Buffer": "9缓冲", "10 Buffer": "10缓冲",
    "15 Buffer": "15缓冲", "5 to 15 Buffer": "5至15缓冲", "2.5 to 15 Buffer": "2.5至15缓冲",
    "20 Floor": "20下限", "30/70": "30/70", "40/60": "40/60", "60/40": "60/40", "80/20": "80/20",
    "Aggressive": "进取", "AI": "人工智能", "and": "与", "&": "与",
}
_TERM = re.compile("(?:" + "|".join(map(re.escape, sorted(_TERMS, key=len, reverse=True))) + r")(?= |$)")
_DURATION = re.compile(r"(\d{1,2}(?:-\d{1,2})?\+?) (Yr|Year|Month)(?= |$)")
_INDEX_NUMBER = re.compile(r"(?:30|40|50|100|200|400|500|600|1000|1500|2000|3000)(?= |$)")


def _translate_terms(text):
    parts = []
    while text:
        if match := _TERM.match(text):
            parts.append(_TERMS[match[0]])
        elif match := _DURATION.match(text):
            parts.append(match[1] + ("个月期" if match[2] == "Month" else "年期"))
        elif parts and (match := _INDEX_NUMBER.match(text)):
            parts.append(match[0])
        else:
            return ""
        text = text[match.end():].lstrip()
    if not parts or parts[0] == "与" or parts[-1] == "与":
        return ""
    label = re.sub(r"(?<=\d) (?=\d)", "·", " ".join(parts)).replace(" ", "")
    return label if re.search(r"[\u4e00-\u9fff]", label) else ""


@lru_cache(maxsize=8192)
def translated_etf_name(full):
    """本机英文全称参考译名；不确定时留空，不推定为发行人官方译名。"""
    # Some local feeds lose the plus sign in e.g. "10+ Year". Avoid
    # turning a damaged lower bound into a different duration.
    if not isinstance(full, str) or len(full) > 256 or re.search(r"\d\s{2,}Year", full):
        return ""
    name = " ".join(full.split())
    if name == "Absolute Select Value ETF":
        # ABEQ dropped “Value” in its 2026 prospectus. Don't import a stale
        # mandate into a new alias: SEC 0001580642-26-004640.
        return ""
    if match := re.fullmatch(r"ProShares (UltraPro Short|UltraPro|UltraShort|Ultra|Short) (.+?)(?: ETF)?", name):
        goal, targets = _PRO_DAILY[match[1]]
        if match[2] in targets:
            return f"{_PRO_NAMES[match[2]]}每日{goal}ETF·ProShares"
        # Let conventional bond funds such as "Ultra Short Duration" use
        # the ordinary full-word rules, never infer gearing from these words.
    if match := re.fullmatch(
        r"BondBloxx Bloomberg (Six Month|(?:One|Two|Three|Five|Seven|Ten|Twenty) Year) Target Duration US Treasury ETF",
        name,
    ):
        period = {"One Year": "1年", "Two Year": "2年", "Three Year": "3年", "Five Year": "5年",
                  "Seven Year": "7年", "Ten Year": "10年", "Twenty Year": "20年", "Six Month": "6个月"}
        return f"BondBloxx彭博{period[match[1]]}目标久期美国国债ETF"
    if match := re.fullmatch(
        r"iShares iBonds 1-5 Year (Corporate|Treasury|TIPS) Ladder ETF", name,
    ):
        asset = {"Corporate": "公司债", "Treasury": "国债", "TIPS": "通胀保值国债"}
        return f"安硕iBonds 1-5年期{asset[match[1]]}阶梯ETF"
    for pattern in _DAILY:
        if match := pattern.fullmatch(name):
            target = _target(match["target"])
            if not target:
                return ""
            side = "做多" if match["side"] in {"Long", "Bull"} else "做空"
            # The strategy must remain visible before a long brand on narrow rows.
            return f"{target}每日{match['n']}倍{side}ETF·{match['brand']}"
    if match := re.fullmatch(r"Roundhill (.+) WeeklyPay ETF", name):
        target = _target(match[1])
        return f"{target}周配策略ETF·Roundhill" if target else ""
    if match := re.fullmatch(r"Innovator Equity Defined Protection ETF - ([12]) Yr(?: to)? ([A-Za-z]+)(?: (20\d\d))?", name):
        month = _MONTH.get(match[2])
        year = match[3] + "年" if match[3] else ""
        return f"股票保护策略ETF·{match[1]}年期·{year}{month}·Innovator" if month else ""
    if match := re.fullmatch(r"Innovator Equity Defined Protection ETF - 6mo (Apr/Oct|Jan/Jul)", name):
        return "股票保护策略ETF·6个月期·" + "/".join(_MONTH[s] for s in match[1].split("/")) + "·Innovator"
    if match := re.fullmatch(
        r"iShares iBonds (?:(Dec|Oct) )?(20\d\d) Term (Corporate|High Yield and Income|TIPS|Muni Bond|Treasury) ETF",
        name,
    ):
        assets = {"Corporate": "公司债", "High Yield and Income": "高息与收益型公司债", "TIPS": "通胀保值国债",
                  "Muni Bond": "市政债", "Treasury": "国债"}
        return f"安硕{match[2]}年{_MONTH.get(match[1], '')}到期{assets[match[3]]}ETF"
    if match := re.fullmatch(
        r"(Invesco BulletShares|Vanguard Target Maturity|State Street My) ?(20\d\d) "
        r"(Corporate|Municipal|High Yield Corporate) Bond ETF", name,
    ):
        brand = {"Invesco BulletShares": "景顺", "Vanguard Target Maturity": "先锋领航", "State Street My": "道富"}[match[1]]
        asset = {"Corporate": "公司债", "Municipal": "市政债", "High Yield Corporate": "高收益公司债"}[match[3]]
        return f"{brand}{match[2]}年到期{asset}ETF"
    if match := re.fullmatch(r"iShares LifePath Target Date (20\d\d) ETF", name):
        return f"安硕LifePath目标日期{match[1]}年ETF"
    family = _BRAND_RE.fullmatch(name)
    if not family:
        return ""
    month = ""
    body = family[2]
    if family[1] in {"Innovator", "FT Vest"}:
        if match := re.fullmatch(r"(.+) ETF(?: ?-)? ([A-Za-z]+)", body):
            month = _MONTH.get(match[2])
            if not month:
                return ""
            body = match[1] + " ETF"
    product = re.fullmatch(r"(.+) (?:ETF(?: Shares| Trust)?|Exchange[- ]Traded Fund)", body)
    if not product and family[1] in {"WisdomTree", "First Trust", "iShares"}:
        product = re.fullmatch(r"(.+) Fund", body)
    if not product:
        return ""
    label = _translate_terms(product[1])
    if not label:
        return ""
    brand = _BRAND[family[1]]
    divider = "·" if brand[-1].isascii() and label[0].isascii() else ""
    suffix = " ETF" if label[-1].isascii() and label[-1].isalpha() else "ETF"
    return f"{brand}{divider}{label}{suffix}" + ("·" + month if month else "")
