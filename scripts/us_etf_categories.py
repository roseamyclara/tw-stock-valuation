"""美股 ETF 分類規則：大類 → 細分類。一檔可以同時屬於好幾類。

先看基金名稱；名稱看不出來的主題，再看公開說明書的投資策略（第四欄）。
生技的療法與疾病分類不在這裡：多數沒有專屬 ETF，由 us_etf_build.py 依持股計算，頁面會寫明。
"""
from __future__ import annotations

import re

R = lambda s: re.compile(s, re.I)  # noqa: E731
STOCK = (r"(?:AAPL|NVDA|TSLA|MSFT|AMZN|META|GOOGL?|COIN|MSTR|PLTR|AMD|SMCI|HOOD|ARM|AVGO|MU|INTC|NFLX|TSM|BABA)")

# (大類, 細分類, 名稱規則, 策略文字規則或 None)
RULES: list[tuple[str, str, str, str | None]] = [
    # ---------------------------------------------------------------- 生技醫療
    ("生技醫療", "生技綜合", r"biotech|biorevolution|life sciences innovation|bioscience", None),
    ("生技醫療", "基因體與精準醫療", r"genom|precision medicine|immunology", r"\b(gene editing|genomics|CRISPR)\b"),
    ("生技醫療", "癌症治療", r"oncolog|cancer", r"oncology companies|companies .{0,60}treatment of cancer"),
    ("生技醫療", "神經科學", r"neuro(?!ne)|autism|brain", r"neuroscience compan"),
    ("生技醫療", "迷幻藥與精神疾病新藥", r"psychedelic", r"psychedelic"),
    ("生技醫療", "減重與 GLP-1", r"\bGLP-?1|weight loss|obesity", r"\bGLP-?1\b"),
    ("生技醫療", "胜肽藥物", r"peptide", r"peptide compan"),
    ("生技醫療", "心血管與代謝疾病", r"heart|cardio", None),
    ("生技醫療", "臨床試驗階段新藥", r"clinical trials|medical breakthroughs", r"clinical trial stage"),
    ("生技醫療", "大型製藥", r"pharma(?!cy)", None),
    ("生技醫療", "醫療器材", r"medical device|health care equipment", None),
    ("生技醫療", "醫療服務與保險", r"health care providers|health care services", None),
    ("生技醫療", "數位醫療與醫療 AI", r"digital health|healthtech|healthcare ai|healthcare technology", r"telemedicine|digital health"),
    ("生技醫療", "高齡化與長壽", r"aging population|longevity consumer", r"aging population"),
    ("生技醫療", "大麻", r"cannabis|alternative harvest", r"cannabis[- ](related )?(compan|business)"),
    ("生技醫療", "中國醫療", r"china.*health|health.*china", None),
    ("生技醫療", "醫療保健綜合", r"health ?care|healthcare|health innovation|heart & health|\bmedical ETF|future health", None),
    ("生技醫療", "寵物與動物保健", r"pet care", r"pet care compan"),
    # ---------------------------------------------------------------- 人工智慧與機器人
    ("人工智慧與機器人", "人工智慧綜合", r"\bA\.?I\.?\b(?!-powered| powered|-managed| enhanced)|artificial intelligence|\bLLM\b|deep learning|neocloud", None),
    ("人工智慧與機器人", "生成式 AI 與大型語言模型", r"generative|\bLLM\b|openai|anthropic|deepmind|agentic|AI lab", r"generative artificial intelligence|large language model"),
    ("人工智慧與機器人", "AI 推論與運算晶片", r"AI (chip|inference|compute|semiconductor)|inference ai", None),
    ("人工智慧與機器人", "AI 資料中心供應鏈", r"data ?center|datacenter|hyperscale|neocloud|bottleneck|cooling|800VDC|picks & shovels", r"data center infrastructure"),
    ("人工智慧與機器人", "AI 電力與電氣化", r"power (infrastructure|ecosystem|&|solutions)|electrification|gigawatt|high voltage|grid|power equity|\bpower ETF", r"electricity demand from (artificial|data)"),
    ("人工智慧與機器人", "機器人與自動化", r"robot|automation|intelligent machines|autonomous technology", r"robotics and automation"),
    ("人工智慧與機器人", "人形機器人", r"humanoid|actuator", r"humanoid"),
    # ---------------------------------------------------------------- 半導體與硬體
    ("半導體與硬體", "半導體綜合", r"semiconductor|chipmaking|(?<!blue )chip\b|foundr|lithography", None),
    ("半導體與硬體", "記憶體", r"memory|\bDRAM\b", r"memory (chip|semiconductor)"),
    ("半導體與硬體", "光通訊與光子", r"photonic|optical|optics", r"photonics"),
    ("半導體與硬體", "被動元件與功率半導體", r"MLCC|capacitor|powersemi", None),
    ("半導體與硬體", "半導體設備與微影", r"lithography|semiconductor equipment", None),
    ("半導體與硬體", "量子運算", r"quantum", r"quantum computing"),
    ("半導體與硬體", "3D 列印", r"3d printing", r"3D printing compan"),
    # ---------------------------------------------------------------- 軟體與網路
    ("軟體與網路", "資安", r"cyber ?security", r"cybersecurity compan"),
    ("軟體與網路", "雲端運算", r"cloud", r"cloud computing compan"),
    ("軟體與網路", "軟體", r"software", None),
    ("軟體與網路", "網際網路", r"internet(?! of)", None),
    ("軟體與網路", "電子商務", r"e-?commerce|online retail|disruptive commerce", r"e-commerce compan"),
    ("軟體與網路", "金融科技與數位支付", r"fintech|digital payment|digital banking|innovative transaction|buy now", r"fintech compan"),
    ("軟體與網路", "電玩與電競", r"gaming(?!.*casino)|video game|esports", r"esports"),
    ("軟體與網路", "元宇宙與虛擬實境", r"metaverse", r"metaverse"),
    ("軟體與網路", "社群與媒體情緒", r"social sentiment|meme", None),
    ("軟體與網路", "5G 與次世代通訊", r"\b5G\b|nextg|connectivity|disruptive communications", r"\b5G\b.{0,40}(network|technolog)"),
    ("軟體與網路", "數位基礎建設", r"digital infrastructure|data & surveillance", None),
    ("軟體與網路", "科技綜合", r"(?<!bio)technolog|\btech\b|nasdaq next|innovation ETF|disrupt", None),
    # ---------------------------------------------------------------- 國防太空與交通
    ("國防、太空與交通", "國防與航太", r"defen[cs]e(?! bond)(?!.*(momentum|allocation|sector))|aerospace|future security|warfare|transatlantic", None),
    ("國防、太空與交通", "無人機", r"drone|urban air", r"\bdrones?\b.{0,80}(compan|technolog|manufactur)"),
    ("國防、太空與交通", "太空", r"\bspace\b|final frontiers|satellite", r"space economy"),
    ("國防、太空與交通", "歐洲國防", r"europe.*(defen|aerospace)|transatlantic|international defense", None),
    ("國防、太空與交通", "韓國國防", r"korea defen", None),
    ("國防、太空與交通", "電動車與自動駕駛", r"electric vehicle|autonomous|self-driving|future vehicles|smart mobility|future mobility|smart transportation|\bEV\b", r"electric vehicles?.{0,60}autonomous"),
    ("國防、太空與交通", "航空公司", r"\bjets\b|airline|commercial aviation", None),
    ("國防、太空與交通", "海運與航運", r"shipping|tanker|dry bulk|\bports\b", None),
    ("國防、太空與交通", "運輸物流", r"transportation(?! & tech)|freight|logistics", None),
    # ---------------------------------------------------------------- 能源
    ("能源", "能源綜合", r"(?<!clean )(?<!wind )(?<!renewable )(?<!green )(?<!future of )\benergy\b(?!.*(clean|transition|renew|storage|solar|drink|remediation))", None),
    ("能源", "油氣探勘與生產", r"exploration|exp\. ?& ?prod|oil index|integrated oil", None),
    ("能源", "油田服務", r"oil (services|equipment)|gas services", None),
    ("能源", "煉油", r"refiner", None),
    ("能源", "中游管線與 MLP", r"\bMLP\b|pipeline|energy infrastructure|midstream", None),
    ("能源", "天然氣股", r"natural gas(?!.*(fund, lp|futures|bloomberg))", None),
    ("能源", "煤炭", r"\bcoal\b", None),
    ("能源", "鈾與核能", r"uranium|nuclear", r"uranium|nuclear (energy|power) compan"),
    ("能源", "太陽能", r"solar", None),
    ("能源", "風電", r"wind energy", None),
    ("能源", "氫能", r"hydrogen", r"hydrogen (fuel|econom|compan)"),
    ("能源", "乾淨能源綜合", r"clean (energy|edge|power)|renewable|energy transition|wilderhill|climatetech|green energy|cleantech|clean tech|low carbon energy", None),
    ("能源", "電網與智慧電力", r"grid|electrification|power infrastructure|high voltage", None),
    ("能源", "電池與儲能", r"battery|energy storage", r"battery (technolog|metals)"),
    ("能源", "碳權", r"carbon (strategy|allowance)", None),
    # ---------------------------------------------------------------- 原物料與礦業
    ("礦業與原物料股", "金礦股", r"gold (&.*)?miner|gold explor|gold and precious metal miner|precious metals miner|gold.*silver miner", None),
    ("礦業與原物料股", "白銀礦股", r"silver miner", None),
    ("礦業與原物料股", "銅礦股", r"copper.*(miner|mining)|copper and electrif", None),
    ("礦業與原物料股", "鋰礦與電池材料", r"lithium", None),
    ("礦業與原物料股", "稀土與戰略金屬", r"rare earth|strategic metals|critical (metals|materials|minerals)", None),
    ("礦業與原物料股", "鎳礦股", r"nickel", None),
    ("礦業與原物料股", "鋼鐵", r"steel(?!path)", None),
    ("礦業與原物料股", "金屬礦業綜合", r"metals (&|and) min|metals & mining|select metals", None),
    ("礦業與原物料股", "原物料綜合", r"materials(?!.*(rare|critical|storage))|natural resources", None),
    ("礦業與原物料股", "農業與食品科技", r"agribusiness|agriculture ETF|agtech|global agriculture", None),
    ("礦業與原物料股", "木材與林業", r"timber", None),
    ("礦業與原物料股", "水資源", r"\bwater\b", r"water (industry|utilities|resources) compan"),
    # ---------------------------------------------------------------- 商品
    ("大宗商品", "黃金", r"(?<!&)\bgold\b(?!en)(?!man)(?!.*(miner|explor|bitcoin|stocks|equity))", None),
    ("大宗商品", "白銀", r"\bsilver\b(?!.*miner)", None),
    ("大宗商品", "鉑金與鈀金", r"platinum|palladium", None),
    ("大宗商品", "銅與工業金屬", r"copper(?!.*(miner|mining|electrif))|base metals", None),
    ("大宗商品", "原油", r"crude oil|\bbrent\b|(united states|db) (12 month )?oil", None),
    ("大宗商品", "天然氣期貨", r"natural gas (fund|fd)|bloomberg natural gas|united states (12 month )?natural gas", None),
    ("大宗商品", "農產品", r"\b(corn|wheat|soybean|sugar)\b|DB agriculture|agriculture commodity", None),
    ("大宗商品", "綜合商品", r"commodit", None),
    # ---------------------------------------------------------------- REITs 與不動產
    ("REITs 與不動產", "REITs 綜合", r"\breits?\b(?!.*preferred)|real estate", None),
    ("REITs 與不動產", "抵押貸款 REIT", r"mortgage (reit|real estate|finance)", None),
    ("REITs 與不動產", "住宅 REIT", r"residential", None),
    ("REITs 與不動產", "工業與物流 REIT", r"industrial real estate", None),
    ("REITs 與不動產", "資料中心與通訊塔 REIT", r"digital infrastructure and real estate|data & infrastructure real estate|disruptive technology real estate|data center reit", None),
    ("REITs 與不動產", "辦公與商用 REIT", r"office and commercial", None),
    ("REITs 與不動產", "淨租賃 REIT", r"net lease", None),
    ("REITs 與不動產", "零售 REIT", r"retail real estate|retail reit", None),
    ("REITs 與不動產", "醫療 REIT", r"health ?care reit|healthcare real estate", None),
    ("REITs 與不動產", "國際 REIT", r"(global|international|ex.?us).*(reit|real estate)|(reit|real estate).*(global|international)", None),
    ("REITs 與不動產", "房屋建商與住宅", r"home ?builder|home construction|housing(?!.*mbs)", None),
    # ---------------------------------------------------------------- 金融
    ("金融", "金融綜合", r"financials?\b(?!.*(preferred|data))|financial services", None),
    ("金融", "銀行", r"\bbanks?\b(?!.*(regional|community))", None),
    ("金融", "區域與社區銀行", r"regional bank|community bank", None),
    ("金融", "保險", r"insurance", None),
    ("金融", "券商與交易所", r"broker-?dealer|capital markets|trading & prediction|financial data", None),
    ("金融", "私募股權與 BDC", r"private equity|\bBDC\b|alternative asset manager|PE/VC|buyout", None),
    # ---------------------------------------------------------------- 消費
    ("消費", "非必需消費", r"consumer (discretionary|cyclicals)|cons\. discret", None),
    ("消費", "必需消費", r"consumer staples|cons\. staples", None),
    ("消費", "食品飲料", r"food & beverage|food innovation|coffee", None),
    ("消費", "零售", r"retail(?!.*(reit|real|decline|online))", None),
    ("消費", "旅遊與休閒", r"travel|leisure|hotel|\bcruise", None),
    ("消費", "餐飲", r"restaurant", None),
    ("消費", "博弈與運動彩券", r"betting|igaming|gambling|digital entertainment|casino", None),
    ("消費", "運動與現場娛樂", r"live and sports|(?<!e)\bsports\b(?! betting)", None),
    ("消費", "美妝保養", r"beauty", None),
    ("消費", "菸草與尼古丁", r"nicotine|tobacco|\bvice\b", None),
    ("消費", "精品", r"luxury", None),
    ("消費", "世代消費與品牌", r"millennial|brands consumption|digital native|consumer trends", None),
    # ---------------------------------------------------------------- 工業、公用、通訊
    ("工業、公用與通訊", "工業綜合", r"\bindustrials?\b(?!.*(real estate|average|dow))|manufactur|industrial renaissance", None),
    ("工業、公用與通訊", "基礎建設", r"(?<!digital )(?<!energy )(?<!power )(?<!ai )(?<!crypto )(?<!fintech )(?<!data )(?<!electrification )infrastructure", None),
    ("工業、公用與通訊", "營建工程", r"building & construction|engineering the future", None),
    ("工業、公用與通訊", "環境服務", r"environmental services|cleaner planet", None),
    ("工業、公用與通訊", "公用事業", r"utilit", None),
    ("工業、公用與通訊", "通訊服務與電信", r"communication services|telecom|comm services", None),
    # ---------------------------------------------------------------- 加密
    ("加密貨幣與區塊鏈", "比特幣", r"bitcoin(?!.*(ether|industry|adopter|corporation))|\bBTC\b", None),
    ("加密貨幣與區塊鏈", "以太幣", r"\bether(eum)?\b", None),
    ("加密貨幣與區塊鏈", "Solana", r"solana|\bSOL\b", None),
    ("加密貨幣與區塊鏈", "XRP", r"\bXRP\b", None),
    ("加密貨幣與區塊鏈", "其他加密幣", r"zcash|dogecoin|\bDOGE\b|litecoin|cardano|avalanche|chainlink|hedera|hbar|\bsui\b|polkadot|hyperliquid|stellar|\bnear\b|\binj\b|\btron\b|aptos", None),
    ("加密貨幣與區塊鏈", "一籃子加密幣", r"crypto (index|5|core|basket)|crypto\b.*\b(20|10)|(20|10) crypto|digital asset (fund|index)|bitcoin & ether", None),
    ("加密貨幣與區塊鏈", "區塊鏈與加密產業股", r"blockchain|crypto (industry|infrastructure|equity)|digital asset (eco|debt)|digital transformation|onchain|bitcoin (adopter|standard|corporation|industry|miner)|skybridge", None),
    # ---------------------------------------------------------------- 國家與區域
    ("國家與區域", "台灣", r"taiwan", None),
    ("國家與區域", "日本", r"(?<!ex )(?<!ex-)(?<!ex- )japan|nikkei|topix", None),
    ("國家與區域", "韓國", r"korea|k-beauty", None),
    ("國家與區域", "中國", r"china|chinese|golden dragon|csi 300|hang seng|chinext|star 50", None),
    ("國家與區域", "香港", r"hong kong", None),
    ("國家與區域", "印度", r"\bindia\b|nifty", None),
    ("國家與區域", "東南亞", r"southeast asia|singapore|malaysia|indonesia|thailand|philippines|vietnam", None),
    ("國家與區域", "澳洲與紐西蘭", r"australia(?!n dollar)|new zealand", None),
    ("國家與區域", "亞洲綜合", r"\basia\b(?!.*(semicon|memory|AI))|pacific", None),
    ("國家與區域", "歐洲綜合", r"europe|eurozone|euro stoxx", None),
    ("國家與區域", "英國", r"united kingdom", None),
    ("國家與區域", "德國", r"germany|\bDAX\b", None),
    ("國家與區域", "法國", r"france", None),
    ("國家與區域", "其他歐洲國家", r"switzerland|italy|spain|netherlands|sweden|norway|denmark|finland|belgium|austria(?!l)|ireland|poland|greece|portugal|turkey", None),
    ("國家與區域", "加拿大", r"canada", None),
    ("國家與區域", "墨西哥", r"mexico", None),
    ("國家與區域", "巴西", r"brazil", None),
    ("國家與區域", "拉丁美洲", r"latin america|chile|peru|argentina|colombia", None),
    ("國家與區域", "以色列", r"israel", None),
    ("國家與區域", "中東", r"saudi|qatar|kuwait|\bUAE\b|middle east", None),
    ("國家與區域", "非洲", r"africa", None),
    ("國家與區域", "新興市場", r"emerging market|emerging econom|\bEM\b(?! debt)|frontier market|developing world", None),
    ("國家與區域", "美國以外已開發市場", r"EAFE|developed (markets? )?ex|international developed|developed international|developed markets|\bex[- ]?u\.?s\.?(a)?\b|international (equity|stock)|world ex", None),
    ("國家與區域", "全球", r"\bACWI\b|msci world|global (equity|stock|100)|total world|all country", None),
    # ---------------------------------------------------------------- 美國大盤與風格
    ("美國大盤與投資風格", "標普 500", r"s&p 500(?!.*(equal|value|growth|dividend|momentum|quality|low vol|covered|premium|ex-|sector|revenue|high beta))", None),
    ("美國大盤與投資風格", "那斯達克 100", r"nasdaq[- ]?100|\bQQQ\b|NASDAQ 100|nasdaq top 30", None),
    ("美國大盤與投資風格", "道瓊工業", r"dow ?(30|jones industrial)|industrial average", None),
    ("美國大盤與投資風格", "美國整體市場", r"total (stock )?market|russell 3000|s&p 1500|broad market|u\.?s\.? equity market|bloomberg 3000", None),
    ("美國大盤與投資風格", "大型股", r"large[- ]?cap|largecap|russell 1000|russell top|mega ?cap|s&p 100\b", None),
    ("美國大盤與投資風格", "中型股", r"mid[- ]?cap|midcap", None),
    ("美國大盤與投資風格", "小型股", r"small[- ]?cap|smallcap|russell ?2000|\bSMID\b", None),
    ("美國大盤與投資風格", "微型股", r"micro[- ]?cap|microcap", None),
    ("美國大盤與投資風格", "科技七巨頭", r"magnificent|mag 7|munificent|\bFANG|MANGOS|hyperscale", None),
    ("美國大盤與投資風格", "成長股", r"\bgrowth\b(?!.*(covered|income|allocation))", None),
    ("美國大盤與投資風格", "價值股", r"\bvalue\b(?!.*line)", None),
    ("美國大盤與投資風格", "高股息與股息成長", r"dividend|high yield equity|cash cows|shareholder yield|aristocrat", None),
    ("美國大盤與投資風格", "動能", r"momentum|relative strength", None),
    ("美國大盤與投資風格", "品質", r"\bquality\b|moat|profitab|free cash flow|cash flow", None),
    ("美國大盤與投資風格", "低波動", r"low volatility|min(imum)? vol|low beta|managed volatility", None),
    ("美國大盤與投資風格", "多因子", r"multi-?factor|\bfactor", None),
    ("美國大盤與投資風格", "等權重", r"equal weight", None),
    ("美國大盤與投資風格", "買回庫藏股", r"buyback", None),
    ("美國大盤與投資風格", "新股上市與分拆", r"\bIPOX?\b|spin-off|spac\b|equity opportunities", None),
    ("美國大盤與投資風格", "ESG 與氣候", r"\bESG\b|climate|sustainab|paris-aligned|carbon transition|low carbon|net zero|social justice|responsible", None),
    ("美國大盤與投資風格", "宗教與價值觀", r"catholic|shariah|halal|biblical|inspire|christian|conservative values|praxis", None),
    ("美國大盤與投資風格", "國會與名人持股", r"congressional|political|guru|hedge industry vip|berkshire|billionaire|founder|insider|inside ownership", None),
    # ---------------------------------------------------------------- 收益與下檔保護
    ("選擇權收益與下檔保護", "單一個股收益", rf"(yieldmax|weeklypay|yieldboost|option income strategy|autocallable {STOCK})(?!.*(portfolio|universe|magnificent|nasdaq|s&p|r2000))", None),
    ("選擇權收益與下檔保護", "掩護性買權與高配息", r"covered call|premium income|buywrite|buy-write|option income|0DTE|weekly distribution|equity income.*option|enhanced income|yieldmax|target income|put-?write|premium yield", None),
    ("選擇權收益與下檔保護", "自動贖回收益", r"autocall", None),
    ("選擇權收益與下檔保護", "緩衝與保本型", r"buffer|floor|protection|\bSOS\b|barrier|defined (outcome|protection)|structured alt|managed floor|accelerat", None),
    ("選擇權收益與下檔保護", "避險股票與尾部風險", r"hedged equity|tail risk|blackswan|equity hedge|hedged advantage", None),
    # ---------------------------------------------------------------- 債券
    ("債券與現金", "短天期國庫券與現金", r"t-bill|0-3 month|1-3 month|3-12 month|money market|treasury bill|box ETF|floating rate treasury|0-1 year|ultra[- ]short|ultrashort (?:income|treasury|bond|duration)|short maturity", None),
    ("債券與現金", "美國公債短中期", r"(1-3|3-7|2|3|5|7|1-5|short|intermediate).*(year|term).*(treasury|government)|treasury (1-3|3-7|7-10|2 year|5 year)|short-term treasury|intermediate-term treasury", None),
    ("債券與現金", "美國公債長天期", r"(20\+?|25\+|10-20|30|long).*(treasury|strips)|treasury.*(20|30|long)|extended duration|zero coupon", None),
    ("債券與現金", "抗通膨債", r"\bTIPS\b|inflation[- ]protected|inflation-linked", None),
    ("債券與現金", "投資等級公司債", r"corporate(?!.*(high|junk))|investment grade(?!.*(preferred|securit))|aaa-a\b|fallen angel", None),
    ("債券與現金", "高收益債", r"high[- ]yield(?!.*(muni|equity|dividend))|junk|fallen angel", None),
    ("債券與現金", "浮動利率與貸款", r"floating[- ]rate(?!.*treasury)|senior loan|bank loan|\bloans?\b", None),
    ("債券與現金", "CLO 與資產抵押", r"\bCLO\b|asset-backed|\bABS\b|CMBS|securitized|structured products", None),
    ("債券與現金", "不動產抵押債", r"\bMBS\b|mortgage-backed|mortgage backed", None),
    ("債券與現金", "市政債", r"muni|tax-exempt|tax-free|tax free", None),
    ("債券與現金", "新興市場債", r"emerging.*(bond|debt)", None),
    ("債券與現金", "國際債", r"(international|global|ex-us|world).*(bond|treasury|fixed)", None),
    ("債券與現金", "可轉債", r"convertible", None),
    ("債券與現金", "優先股", r"preferred", None),
    ("債券與現金", "目標到期債", r"(20[2-6]\d).*(bond|term|corporate|muni|treasury|maturity)|bulletshares|ibonds|target maturity", None),
    ("債券與現金", "私募信貸", r"private credit|private ABS|public & private", None),
    ("債券與現金", "綜合債券", r"aggregate|total bond|core bond|core plus|total return(?!.*(tracker|convert|equity|hedge))|multisector|fixed income|strategic income|\bbond\b(?!.*(muni|high|emerging|corporate|treasury|term|international|global))", None),
    # ---------------------------------------------------------------- 另類與配置
    ("資產配置與另類策略", "股債配置", r"allocation|balanced|60/40|lifepath|target date|endowment|all weather", None),
    ("資產配置與另類策略", "管理期貨與趨勢", r"managed futures|trend", None),
    ("資產配置與另類策略", "多空與市場中立", r"long/short|market neutral|anti-beta|absolute return", None),
    ("資產配置與另類策略", "併購套利與事件", r"merger|event-driven", None),
    ("資產配置與另類策略", "波動率", r"\bVIX\b|volatility futures|mid-term futures", None),
    ("資產配置與另類策略", "風險平價與報酬堆疊", r"risk parity|return stacked", None),
    ("資產配置與另類策略", "實質資產與抗通膨", r"real assets?|inflation(?!.*(protected|linked))|hard assets", None),
    ("資產配置與另類策略", "外幣匯率", r"currencyshares|currency strategy|dollar (index|bullish|bearish)|\byen\b|\beuro\b(?!.*stoxx)|emerging currency", None),
    ("資產配置與另類策略", "避險基金策略", r"hedge (fund|replication|multi)|multi-strategy|global macro", None),
]
_C = [(g, c, R(n), R(s) if s else None) for g, c, n, s in RULES]

_EXCL = R(r"exclud|not (invest|include|hold)|screen(s|ed) out|derive[sd]? .{0,30}revenue from (alcohol|tobacco)")
_INCOME = R(r"yieldmax|weeklypay|yieldboost|autocall|option income|buffer")

GROUPS = list(dict.fromkeys(r[0] for r in RULES)) + ["槓桿與反向"]



def leverage(name: str) -> float | None:
    """名稱寫明的每日槓桿倍數；反向為負。一般 ETF 回 None。"""
    if re.search(r"^proshares ultra vix", name, re.I):
        return 1.5
    if re.search(r"^proshares short vix", name, re.I):
        return -0.5
    if re.search(r"ultra[- ]?short[- ](term|income|bond|duration|maturity|muni|government|treasury bond)|long/short|short[- ](term|duration|maturity|horizon)|ultrashort income|buffer|private-public|private credit", name, re.I):
        return None
    m = re.search(r"(?<![\w.])([-+]?)(\d(?:\.\d+)?)(?:\s?[xX?](?![\w-])|(?= (?:leveraged|inverse)\b))", name, re.I)
    bear = re.search(r"\b(bear|inverse|short|ultrashort)\b", name, re.I)
    if m:
        v = float(m.group(2))
        if v == 1 and not bear and not m.group(1) == "-":
            return None
        return -v if bear or m.group(1) == "-" else v
    if re.search(r"\bultrapro short\b", name, re.I):
        return -3.0
    if re.search(r"\bultrapro\b", name, re.I):
        return 3.0
    if re.search(r"^proshares ultrashort\b", name, re.I):
        return -2.0
    if re.search(r"^proshares ultra\b", name, re.I):
        return 2.0
    if re.search(r"^proshares short\b|\bdaily .*(bear|inverse)|decline of the retail", name, re.I):
        return -1.0
    if re.search(r"^leverage shares?\b|^leverage ", name, re.I):
        return 2.0
    return None


_BROAD = R(r"s&p|nasdaq|qqq|russell|dow|msci|ftse|semicond|biotech|treasury|year|gold|silver|oil|gas|bank|sector|real estate|energy|tech|"
           r"health|financ|util|industr|consumer|material|retail|homebuild|aerospace|internet|vix|euro|yen|bond|small|mid|large|u\.s\.|china|korea|"
           r"japan|brazil|mexico|india|emerging|eafe|taiwan|innovation|miner|cloud|cyber|robot|quantum|memory|dram|space|drone|ai and|magnificent|"
           r"top 5|fang|transport|communication|corn|wheat|copper|platinum|palladium|uranium|nuclear|rare earth|travel|airline|crypto|photonic|"
           r"pharma|dividend|growth|value|total|world|500|100|index|portfolio|triple threat|founder|lithography|bitcoin|ether|solana|xrp")


def single_stock(name: str) -> bool:
    """每日槓桿或反向、且標的是單一公司股票（名稱裡沒有任何指數、產業或商品字眼）。"""
    return leverage(name) is not None and not _BROAD.search(re.sub(r"^(Corgi|Direxion|Defiance|T-Rex|Tradr|GraniteShares|Leverage Shares?|ProShares|MicroSectors|Tuttle Capital)", "", name, flags=re.I))


def classify(name: str, strategy: str = "") -> list[tuple[str, str]]:
    """策略文字要出現兩次以上、前面不是「排除」，才算這個主題；槓桿型與收益型只看名稱。"""
    s = strategy[:2200]
    if leverage(name) is not None or _INCOME.search(name):
        s = ""
    out = []
    for g, c, n, t in _C:
        if n.search(name):
            out.append((g, c))
        elif t and s:
            hits = [m for m in t.finditer(s) if not _EXCL.search(s[max(0, m.start() - 160):m.start()])]
            if len(hits) >= 2:
                out.append((g, c))
    return out
