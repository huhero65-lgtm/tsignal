SRC = [('网传课件《分时卖出法则》六张图（用户提供，原作者不详）', '')]
DATA = [('做T系统研究：research/exp_fenshi.py（自选 10 只 2020–2026 年 5 分钟K线）', ''),
        ('research/exp_gap.py（全市场 2015–2026 年日线，18.1 万次高开）', '')]

FIG = lambda k, cap: f'<figure class="fsfig"><div id="fs-fig-{k}" class="fsbox" role="img" aria-label="{cap}"></div><figcaption class="small">{cap}</figcaption></figure>'

BOOK = {
 'id': 'fenshi',
 'title': '分时卖出法则',
 'short': '分时卖出',
 'added': '2026-12-17',
 'subtitle': '六种该卖的分时图：独立高开、开盘旗杆、高位剧烈震荡、阶梯阴跌、拉升无量、低开高走量缩；每条配示意图、判断工具和数据检验（序＋七章）',
 'tagline': '一句话：分时图上，价格走在量前面、走在均价线前面，就是该先卖的时候；但六条法则不一样准，按数据给它们排个先后。',
 'search': '按网传《分时卖出法则》六张图整理的网页学习版：序加七章，讲分时图怎么看，六条分时卖出法则（大盘平开个股独立高开 4% 以上减仓、开盘拉旗杆、高位盘中剧烈震荡、阶梯式阴跌、快速拉升量能不持续均价线没跟上、低开高走量能萎缩），最后把分时卖点和日线量价、做T买回串成流程。每章有示意分时图、判断工具、记住三句、练习，以及用全市场日线和自选股 5 分钟K线做的数据检验，附误区表和自测题。',
 'source': '网传课件《分时卖出法则》六张图（用户提供）；数据检验来自做T系统研究脚本 exp_fenshi.py、exp_gap.py',
 'footer': '按网传《分时卖出法则》六张图改写，配图是示意图，不是原图；每章的“数据怎么说”来自做T系统的研究脚本，样本和口径写在章里。',
 'reading_note': '六条法则来自网上流传的一套课件图（用户提供，原作者不详），原文每条只有两三句话，本书按原意展开讲解，原话只摘最短的一句。每章的“数据怎么说”是做T系统自己做的检验：法则一用全市场 2015–2026 年日线；法则二到六用自选的 10 只股票 2020–2026 年 5 分钟K线，样本小、以创业板和科创板为主，结论只能当参考。',
 'reading': [
  ('分时卖出法则（网传课件六张图）', '', '用户提供的六张图，原作者不详'),
  ('分时法则检验（做T系统研究）', '', 'research/exp_fenshi.py：自选 10 只股票 2020–2026 年 5 分钟K线，结果在 research/results/fenshi_rules.csv'),
  ('高开之后开盘买的底数（做T系统研究）', '', 'research/exp_gap.py：全市场主板 2015–2026 年 18.1 万次高开，docs/strategy.md 第 4.31 节'),
  ('养家心法（本站）', '../yangjia/', '分歧与一致：盘中剧烈震荡就是分歧，高位的分歧多半是出货'),
  ('龙行刺情绪周期（本站）', '../longxingci/', '卖点一章：日线层面什么时候该走'),
 ],
 'chapters': [
 {'id': 'xu', 'nav': '序', 'title': '分时图怎么看，六条法则讲什么',
  'body': '''<style>.fsfig{margin:18px 0;max-width:40em}.fsbox{border:1px solid var(--line);border-radius:12px;padding:8px;background:var(--bg)}.fsfig figcaption{margin-top:6px}</style>
    <p>做T的第一步往往是卖：手里有底仓，盘中冲高先卖一部分，回落再买回来。卖在哪一分钟，决定了这一轮能赚多少。这本小书讲六种“该先卖”的分时图。</p>
    <h3>分时图上看四样东西</h3>
    <ol>
      <li><b>价格线</b>：每分钟的成交价。</li>
      <li><b>均价线</b>：从开盘到现在所有成交的平均价，可以理解为“今天买进来的人的平均成本”。价格在均价线上方，今天买的人整体赚钱；跌到下方，整体亏钱。</li>
      <li><b>昨收线</b>：昨天的收盘价，图上那条 0% 的横线。</li>
      <li><b>量柱</b>：每分钟成交多少。价格涨，量要跟着放大才说明有人真金白银在买；价格涨、量却缩，说明是少数几笔单子拉上去的。</li>
    </ol>
    ''' + FIG('xu', '示意图：价格线（黑）、均价线（橙）、昨收线（虚线）、量柱（红涨绿跌）') + '''
    <h3>六条法则，一句话版</h3>
    <ol>
      <li>大盘平开甚至低开，个股却独立高开 4% 以上：先减仓。</li>
      <li>开盘几分钟拉出一根旗杆：多半是出货，冲高就卖。</li>
      <li>连涨之后盘中剧烈震荡：分歧严重，高位多是出货。</li>
      <li>阶梯式阴跌，高点一个比一个低：果断撤。</li>
      <li>快速拉升但量能跟不上、均价线没跟上：调头那一刻卖。</li>
      <li>低开高走时看量：量能萎缩就择机离场。</li>
    </ol>
    <h3>这本书多做了一件事</h3>
    <p>原图每条只有两三句，还带着“必有妖”“必跌”这样的字眼。每章后面多了一个“数据怎么说”：法则一用全市场十年日线检验，其余五条用自选股的 5 分钟K线检验。结论是：法则一、二最靠得住，三、四有一点用，五、六单独用基本没优势。所以第七章把它们排了先后，和日线量价、做T买回串成一个流程。</p>''',
  'keys': ['均价线是今天买进来的人的平均成本。', '价格涨、量不跟，就是少数单子在拉。', '六条法则不一样准，先用靠得住的。'],
  'do': '打开一只自选股今天的分时图，找出价格线、均价线、昨收线和量柱，说出现在价格在均价线上方还是下方。',
  'side': '''<h3>六条法则，数据排个队</h3>
<table class="stack" style="font-size:14px"><thead><tr><th>法则</th><th>数据检验</th></tr></thead><tbody>
<tr><td><a href="#c1">一 独立高开 4%+</a></td><td><b style="color:var(--red)">靠得住</b></td></tr>
<tr><td><a href="#c2">二 开盘拉旗杆</a></td><td><b style="color:var(--red)">靠得住</b></td></tr>
<tr><td><a href="#c3">三 高位剧烈震荡</a></td><td>有一点用</td></tr>
<tr><td><a href="#c4">四 阶梯式阴跌</a></td><td>有一点用（次日更明显）</td></tr>
<tr><td><a href="#c5">五 拉升量能不持续</a></td><td style="color:var(--mute)">单独用没优势</td></tr>
<tr><td><a href="#c6">六 低开高走量萎缩</a></td><td style="color:var(--mute)">单独用没优势</td></tr>
</tbody></table>
<p class="small" style="margin:10px 0 0">细节见各章“数据怎么说”。</p>'''},

 {'id': 'c1', 'nav': '独立高开', 'title': '法则一：大盘平开，个股独立高开 4% 以上，先减仓',
  'quote': ('事出反常必有妖。', '课件原话'),
  'src': SRC,
  'body': '''<p>课件的意思是：大盘平开甚至低开，个股却高开 4 个点以上，如果没有利好消息，这种高开大概率是出货，应该减仓。</p>
    ''' + FIG('c1', '示意图：大盘平开，个股高开 4.6%，开盘后一路走低') + '''
    <h3>为什么</h3>
    <p>集合竞价的价格是买卖双方报出来的。大盘没动，个股却高开一大截，说明有人在竞价里用较高的价格挂了买单。如果没有公告、没有板块一起动，这种“孤零零的高开”常见的目的是把价格抬起来，好在开盘后把筹码卖给追进来的人。开盘价就是当天最高点、然后一路往下，是这类走势最典型的样子。</p>
    <h3>什么时候不适用</h3>
    <ul>
      <li><b>有实质利好</b>：前一晚出了业绩预增、重大合同、重组之类的公告，高开是消化消息，不算反常。</li>
      <li><b>板块一起高开</b>：同一个题材好几只一起高开，是板块效应，不是单只票的“妖”。</li>
      <li><b>龙头的竞价</b>：情绪好的时候，龙头高开是常态（见本站《养家心法》），但普通跟风股的独立高开要小心。</li>
    </ul>
    <div class="box"><h4>数据怎么说</h4>
    <p>全市场主板、非 ST、成交额 3000 万以上，2015 年 9 月到 2026 年 12 月，共 18.1 万次高开 2%–9.5%，统计开盘买入拿到收盘的结果（等于“开盘不卖、拿到收盘”的得失）：</p>
    <table class="stack" style="font-size:14px"><thead><tr><th>情形</th><th>收盘比开盘平均</th><th>收在开盘价上方</th></tr></thead><tbody>
    <tr><td>大盘平开或低开，个股高开 2%–4%</td><td>−0.19%</td><td>43.5%</td></tr>
    <tr><td>大盘平开或低开，个股高开 4%–6%</td><td><b>−0.72%</b></td><td>42.6%</td></tr>
    <tr><td>大盘平开或低开，个股高开 6%–9.5%</td><td><b>−1.87%</b></td><td>48.9%</td></tr>
    <tr><td>大盘普遍高开 0.5% 以上，个股高开 2%–4%</td><td>+0.17%</td><td>48.3%</td></tr>
    </tbody></table>
    <p>结论：法则成立。独立高开 4% 以上，开盘不卖、拿到收盘平均吃亏 0.7–1.9 个百分点，而且高开越多越亏。大盘普遍高开时小幅高开反而还行，这正是“事出反常”的反面。</p></div>''',
  'keys': ['大盘没动、个股独立高开 4% 以上，先减仓。', '有实质利好、板块一起高开，不算反常。', '高开越多，开盘不卖越吃亏。'],
  'do': '明天 9:25 竞价结束后，在自选里找出高开 4% 以上的票，查一下大盘和它的板块开盘怎样，用右边的工具判断要不要减仓，收盘后看结果。',
  'side': '''<h3>高开要不要减仓</h3>
<div class="grid2"><label class="f">个股开盘涨幅（%）<input type="number" id="fs-g1" inputmode="decimal" value="4.6" step="0.1"></label><label class="f">大盘开盘涨幅（%）<input type="number" id="fs-g2" inputmode="decimal" value="0" step="0.1"></label></div>
<p class="small" style="margin:10px 0 6px">高开的原因：</p>
<div class="seg" id="fs-gwhy"><button type="button" data-k="none" aria-pressed="true">没有利好</button><button type="button" data-k="news">有实质利好</button><button type="button" data-k="sector">板块一起高开</button></div>
<p class="tout" id="fs-gout" aria-live="polite"></p>'''},

 {'id': 'c2', 'nav': '拉旗杆', 'title': '法则二：开盘拉出旗杆，冲高就卖',
  'quote': ('拉出旗杆后下跌。', '课件图注'),
  'src': SRC,
  'body': '''<p>“旗杆”是指开盘后几分钟里，几笔大单把价格突然拉高，分时图上像竖起一根杆子，之后价格掉头往下。课件认为这多是庄家出货。</p>
    ''' + FIG('c2', '示意图：开盘几分钟拉高 3% 以上（旗杆），量集中在那几分钟，之后一路回落') + '''
    <h3>怎么认</h3>
    <ol>
      <li><b>时间</b>：开盘后 5–20 分钟内。</li>
      <li><b>幅度</b>：几分钟内拉高 3% 以上，角度很陡。</li>
      <li><b>量</b>：量集中在拉升那几分钟，是全天平均的好几倍，之后量迅速萎缩。</li>
      <li><b>回落</b>：到 10 点前后，价格已经回吐了旗杆的一半以上。</li>
    </ol>
    <h3>为什么</h3>
    <p>真正想做多的资金不会只在开盘几分钟出手，拉完就走。几笔单子快速拉高，吸引看到异动的人追进来，拉的人顺势把筹码卖给他们，这就是“拉高出货”。看到旗杆，不要追；手里有货，冲高就是卖点。</p>
    <h3>怎么卖</h3>
    <p>最好在旗杆冲高的过程中分批卖；没来得及，等它回落到一半、反抽不过旗杆顶时卖。旗杆之后再横住、放量重新站上旗杆顶的，说明有新资金接力，另当别论。</p>
    <div class="box"><h4>数据怎么说</h4>
    <p>自选 10 只股票，2020–2026 年 5 分钟K线，按“开盘后 20 分钟内冲高 3% 以上、这几根量是全天平均 3 倍以上、到 10:00 回吐一半以上”找到 378 次。10:00 卖掉和拿着相比：</p>
    <ul><li>拿到收盘平均再少 0.37%，拿到次日收盘平均少 0.55%；</li><li>卖对的比例 57%（收盘）、58%（次日）。</li></ul>
    <p>结论：成立，在五条分时法则里最明显。样本只有 10 只，以创业板、科创板为主。</p></div>''',
  'keys': ['开盘几分钟几笔大单拉出的旗杆，多半是出货。', '看到旗杆不追；手里有货冲高就卖。', '旗杆后放量重新站上杆顶，另当别论。'],
  'do': '这周每天 9:50 看一眼自选，有没有拉出旗杆的；记下来，收盘时对照右边的清单，看哪几条最能分辨真假。',
  'side': '''<h3>是不是旗杆</h3><p class="small" style="margin:0 0 6px">开盘后 20 分钟内看到急拉，逐条勾选：</p>
<div class="ckl" id="fs-flag">
<label><input type="checkbox" data-w="2"><span>几分钟内拉高 3% 以上，角度很陡</span></label>
<label><input type="checkbox" data-w="2"><span>量集中在拉升那几分钟，是平时的好几倍</span></label>
<label><input type="checkbox" data-w="2"><span>拉完量马上缩、价格开始往回走</span></label>
<label><input type="checkbox" data-w="1"><span>没有公告、板块里只有它在动</span></label>
<label><input type="checkbox" data-w="1"><span>这只票已经连涨好几天（高位）</span></label>
<label><input type="checkbox" data-w="-2"><span>回落后放量重新站上了旗杆顶</span></label>
</div><p class="tout" id="fs-flagout" aria-live="polite"></p>'''},

 {'id': 'c3', 'nav': '剧烈震荡', 'title': '法则三：连涨之后盘中剧烈震荡，高位多是出货',
  'quote': ('剧烈震荡说明资金分歧严重。', '课件原话（大意）'),
  'src': SRC,
  'body': '''<p>课件说：盘中剧烈震荡，如果出现在连续上涨的末端，说明资金分歧严重，高位出现这种形态多是主力在出货。</p>
    ''' + FIG('c3', '示意图：连涨之后，盘中上下大幅来回，重心逐步下移') + '''
    <h3>为什么</h3>
    <p>剧烈震荡就是买卖双方同时都很积极：一会儿有人大单往上买，一会儿有人大单往下砸。用《养家心法》的话说，这是“分歧”。分歧本身不分好坏，关键看位置：低位的分歧可能是换手，连涨之后高位的分歧，往往是先进来的人在卖、后进来的人在接，主力借着震荡把筹码派发出去。</p>
    <h3>和日线量价连起来看</h3>
    <p>盘中剧烈震荡的日子，日线上通常是放出大量、上下影线都长的K线。做T系统检验过：连涨一段之后放量（“放量拉升末端”“量价同步放大上涨波”），之后 10 天平均比市场少涨约 1.4%，是用户七张量价图里最靠得住的一条（见做T系统个股页的“量价形态”）。分时剧烈震荡，常常就是这根日线大量在盘中的样子。</p>
    <div class="box"><h4>数据怎么说</h4>
    <p>自选 10 只，5 分钟K线，按“前 5 天涨 15% 以上、上午 5 分钟涨跌超过 1% 的有 6 根以上、上午振幅 6% 以上”找到 185 次。11:30 卖掉和拿着相比：拿到收盘平均少 0.22%，拿到次日收盘少 0.53%；卖对的比例 56%、55%。</p>
    <p>结论：有一点用，次日更明显，但样本少，单看这一天的震荡还不够有把握；和日线的放量见顶信号一起出现时再卖更稳。</p></div>''',
  'keys': ['剧烈震荡 = 分歧严重。', '低位的分歧可能是换手，高位的分歧多是出货。', '和日线放量见顶一起出现时再卖更稳。'],
  'do': '找一只最近连涨过的自选股，回看它涨到顶那几天的分时图，有没有出现剧烈震荡？用右边的工具算一下。',
  'side': '''<h3>高位震荡要不要卖</h3>
<div class="grid2"><label class="f">前 5 天涨幅（%）<input type="number" id="fs-v1" inputmode="decimal" value="18"></label><label class="f">上午振幅（%）<input type="number" id="fs-v2" inputmode="decimal" value="7"></label><label class="f">上午 5 分钟涨跌超过 1% 的根数<input type="number" id="fs-v3" inputmode="numeric" value="7"></label></div>
<div class="ckl" style="margin-top:8px"><label><input type="checkbox" id="fs-v4"><span>日线上这几天放了大量（个股页出现“放量拉升末端”等见顶类形态）</span></label></div>
<p class="tout" id="fs-vout" aria-live="polite"></p>'''},

 {'id': 'c4', 'nav': '阶梯阴跌', 'title': '法则四：阶梯式阴跌，一浪低过一浪，果断撤',
  'quote': ('一浪比一浪低。', '课件原话'),
  'src': SRC,
  'body': '''<p>阶梯式下跌：分时图上，每一波反弹的高点都比上一波低，每一波下跌的低点也比上一波低，价格像下台阶一样一级一级往下走，而且一直压在均价线下方。课件说遇到这种形态要果断撤离、换股，短线还会跌。</p>
    ''' + FIG('c4', '示意图：高点一个比一个低，低点一个比一个低，价格压在均价线下') + '''
    <h3>为什么</h3>
    <p>每次反弹都到不了上一个高点，说明每到一个价位就有人在卖，而且卖的人比买的人坚决；每次下跌都创新低，说明买的人一直在退。这种“没有大跌、但一直在跌”的走势叫阴跌，比一根大阴线更磨人：持有的人总觉得跌得不多，等等看，结果越等越低。</p>
    <h3>怎么用</h3>
    <ul>
      <li>把上午按半小时分成四段，看每段的最高价和最低价：四段高点逐段下降、低点也逐段下降，就是阶梯。</li>
      <li>反弹到均价线附近却站不上去，是这段里最好的卖点。</li>
      <li>如果在某个台阶上放量止跌、重新站上均价线，阶梯就被打破了。</li>
    </ul>
    <div class="box"><h4>数据怎么说</h4>
    <p>自选 10 只，5 分钟K线，按“上午四个半小时段高点逐段下降、低点逐段下降、10 点以后价格九成时间在均价线下”找到 711 次。11:30 卖掉和拿着相比：拿到收盘只少 0.06%，拿到次日收盘少 0.35%；卖对的比例 54%、55%。</p>
    <p>结论：当天下午不一定还跌多少，但第二天偏弱。对做T来说，它更像“今天别急着买回”的提醒。</p></div>''',
  'keys': ['高点一个比一个低、低点一个比一个低，就是阶梯阴跌。', '反弹到均价线站不上去，是最好的卖点。', '数据上它更多是次日偏弱：别急着买回。'],
  'do': '收盘后找一只今天阴跌的自选股，把上午四个半小时段的最高价和最低价填进右边的工具，看是不是阶梯。',
  'side': '''<h3>是不是阶梯</h3><p class="small" style="margin:0 0 6px">上午每半小时的最高价和最低价：</p>
<div class="grid2" id="fs-st"></div>
<div class="ckl" style="margin-top:8px"><label><input type="checkbox" id="fs-stv" checked><span>10 点以后价格基本都在均价线下方</span></label></div>
<p class="tout" id="fs-stout" aria-live="polite"></p>'''},

 {'id': 'c5', 'nav': '拉升无量', 'title': '法则五：快速拉升，量能不持续、均价线没跟上，调头就卖',
  'quote': ('调头一刻就是卖点。', '课件原话'),
  'src': SRC,
  'body': '''<p>课件说：股价快速拉升，但量能没有持续放大，均价线也没有跟上，价格调头的那一刻就是卖点。</p>
    ''' + FIG('c5', '示意图：快速拉升时量先大后小，均价线远远落在后面，调头处卖') + '''
    <h3>三个要素</h3>
    <ol>
      <li><b>快速拉升</b>：半小时以内涨 3% 以上。</li>
      <li><b>量能不持续</b>：拉升前半段量大，后半段量反而缩了。真正的拉升，越往上量越大，因为越往上卖的人越多，需要更多的买盘接。</li>
      <li><b>均价线没跟上</b>：价格离均价线越来越远（高出 2% 以上），说明今天大部分成交都在下面，只是最后一小段被拉了上去。</li>
    </ol>
    <p>三条都满足，价格出现第一个回落，就是课件说的卖点。</p>
    <h3>为什么单独用要小心</h3>
    <p>A 股日内拉升后回落非常常见，但回落之后第二天未必弱。做T时在“调头一刻”卖出，经常是卖完又被拉回去。这条法则更适合用来<b>决定冲高时卖多少</b>，而不是作为唯一的卖出理由。</p>
    <div class="box"><h4>数据怎么说</h4>
    <p>自选 10 只，5 分钟K线，按“30 分钟内从低点涨 3% 以上、最近 3 根量小于之前 3 根、价格高出均价线 2% 以上、下一根回落”找到 994 次（一天最多算一次）。调头时卖掉和拿着相比：拿到收盘反而多 0.03%，拿到次日收盘多 0.19%。</p>
    <p>结论：在这个样本里不成立，单独用没有优势。可能的原因：拉升后的回落多数只是正常回档；“量能不持续”在 5 分钟K线上判断得太粗。和日线的放量见顶信号、高位一起用时可能不同，这一点还没有检验。</p></div>''',
  'keys': ['真拉升越往上量越大；量先大后小是虚拉。', '价格远离均价线，说明大部分成交在下面。', '数据上单独用没优势：用来决定卖多少，别当唯一理由。'],
  'do': '下次自选股盘中快速拉升时，记下拉升幅度、前后半段的量、离均价线多远，用右边的工具判断，收盘和第二天对一下结果。',
  'side': '''<h3>这次拉升该卖多少</h3>
<div class="grid2"><label class="f">拉升幅度（%）<input type="number" id="fs-p1" inputmode="decimal" value="3.5"></label><label class="f">用时（分钟）<input type="number" id="fs-p2" inputmode="numeric" value="20"></label><label class="f">后半段量 ÷ 前半段量<input type="number" id="fs-p3" inputmode="decimal" value="0.6" step="0.1"></label><label class="f">高出均价线（%）<input type="number" id="fs-p4" inputmode="decimal" value="2.5" step="0.1"></label></div>
<div class="ckl" style="margin-top:8px"><label><input type="checkbox" id="fs-p5"><span>位置在高位，或日线出现了放量见顶类形态</span></label></div>
<p class="tout" id="fs-pout" aria-live="polite"></p>'''},

 {'id': 'c6', 'nav': '低开高走', 'title': '法则六：低开高走，看量能，量萎缩就择机离场',
  'quote': ('量能萎缩要择机离场。', '课件原话'),
  'src': SRC,
  'body': '''<p>课件说：低开高走的时候，重点看量能；上涨时量能萎缩，要择机离场。</p>
    ''' + FIG('c6', '示意图：低开 3% 后快速拉回，量越涨越小，冲到昨收上方后回落') + '''
    <h3>为什么</h3>
    <p>低开之后往上拉，是在收复失地。开盘那一段量大，是恐慌盘在卖、抄底的在买；往上拉的过程中如果量越来越小，说明追上来的买盘不多，主要靠惯性和少量单子，拉到昨收附近、前一天的套牢盘一卖，就上不去了。反过来，低开高走一路放量、稳稳站在均价线上方，才是真正的“低开高走”。</p>
    <h3>怎么用</h3>
    <ul>
      <li>看拉升过程中的量：后半程的量明显小于前半程，就准备卖。</li>
      <li>价格接近昨收、或者接近前一天的高点，是常见的卖点。</li>
      <li>做T的人如果开盘低吸了，这里正好是卖回去的位置。</li>
    </ul>
    <div class="box"><h4>数据怎么说</h4>
    <p>自选 10 只，5 分钟K线，按“开盘低于昨收 2% 以上、从早盘低点涨 4% 以上、之后 3 根量不到上涨段平均的一半、价格调头”找到 97 次。卖掉和拿着相比：拿到收盘只少 0.03%，拿到次日收盘少 0.33%；卖对的比例 53%、47%。</p>
    <p>结论：样本很少，当天几乎没有差别，单独用没有优势。把它当成做T“低吸之后卖回去”的参考位置，比当成离场信号更合适。</p></div>''',
  'keys': ['低开高走，看拉升过程的量。', '量越涨越小、接近昨收或前高，准备卖。', '数据上单独用没优势：当成低吸后卖回的位置。'],
  'do': '下次自选股低开时，记下开盘涨幅和低点；如果它拉起来，看量是越来越大还是越来越小，用右边的工具判断。',
  'side': '''<h3>低开高走，量够不够</h3>
<div class="grid2"><label class="f">开盘涨幅（%）<input type="number" id="fs-l1" inputmode="decimal" value="-3" step="0.1"></label><label class="f">现在涨幅（%）<input type="number" id="fs-l2" inputmode="decimal" value="0.8" step="0.1"></label><label class="f">后半程量 ÷ 前半程量<input type="number" id="fs-l3" inputmode="decimal" value="0.5" step="0.1"></label></div>
<div class="ckl" style="margin-top:8px"><label><input type="checkbox" id="fs-l4" checked><span>价格在均价线上方</span></label></div>
<p class="tout" id="fs-lout" aria-live="polite"></p>'''},

 {'id': 'c7', 'nav': '串起来', 'title': '串起来：日线定要不要卖，分时定在哪卖，做T定怎么买回',
  'quote': ('先看日线，再看分时。', '本书总结'),
  'src': DATA,
  'body': '''<p>六条分时法则各管一种情形，单独用时准确度差别很大。把它们放进做T的流程里，按“日线 → 分时 → 买回”三步用，效果更稳。</p>
    <h3>第一步：日线决定今天要不要准备卖</h3>
    <p>做T系统的个股页有“量价形态”，收盘推送里有“量价提醒”。四个检验成立的见顶类形态出现时，第二天就该准备先卖一部分：</p>
    <ul>
      <li>放量拉升末端、量价同步放大上涨波：之后 10 天平均比市场少涨约 1.4%；</li>
      <li>高位天量：少涨约 1.0%；</li>
      <li>缩量涨停（一致）：第二天没一字开盘的话，之后 10 天平均少涨约 4%。</li>
    </ul>
    <p>做T信号（缠论等指标）给出“卖出”的，同样是准备卖的理由。</p>
    <h3>第二步：分时决定在哪一分钟卖</h3>
    <ol>
      <li><b>9:25 看竞价</b>：大盘平开、个股独立高开 4% 以上（法则一）→ 开盘先卖一部分。</li>
      <li><b>9:30–10:00 看旗杆</b>：开盘拉旗杆（法则二）→ 冲高卖，最晚 10 点前回落过半时卖。</li>
      <li><b>盘中看分歧</b>：高位剧烈震荡（法则三）→ 反弹时卖。</li>
      <li><b>午盘看阶梯</b>：阶梯阴跌（法则四）→ 反弹到均价线站不上时卖，并且今天别急着买回。</li>
      <li><b>拉升无量、低开高走量缩</b>（法则五、六）→ 只决定冲高时多卖一点还是少卖一点。</li>
    </ol>
    <h3>第三步：做T决定怎么买回</h3>
    <p>正T卖出之后，按做T系统给的回补价（止盈）或止损价买回；没到回补价、也没到止损价的，按系统规则最多等 15 个交易日。阶梯阴跌、放量见顶之后，不要当天就急着买回。</p>
    <h3>记录才能变准</h3>
    <p>每次按分时法则卖出，记下用的是哪一条、卖价、当天收盘和第二天收盘。攒够二三十次，你就知道哪条法则在你的股票上最准。右边的工具就是这个记录本。</p>''',
  'keys': ['先看日线：有见顶类形态或卖出信号，才准备卖。', '再看分时：靠得住的法则一、二优先，三、四其次。', '卖完按做T的回补价和止损价买回，阴跌和放量见顶后别急着买回。'],
  'do': '这个月每次按分时法则卖出，都记到右边的记录本里，月底看哪一条在你的股票上卖对的比例最高。',
  'side': '''<h3>分时卖出记录本</h3><p class="small" style="margin:0 0 6px">记在这台设备上：</p>
<div class="grid2"><label class="f">股票<input id="fs-rn" placeholder="例：华丰科技"></label><label class="f">用的法则<select id="fs-rr" style="min-height:44px;font-size:16px;border:1.5px solid var(--line);border-radius:8px;background:var(--bg);color:var(--ink);padding:8px"><option value="1">一 独立高开</option><option value="2">二 拉旗杆</option><option value="3">三 剧烈震荡</option><option value="4">四 阶梯阴跌</option><option value="5">五 拉升无量</option><option value="6">六 低开高走量缩</option></select></label><label class="f">卖出价<input type="number" id="fs-rp" inputmode="decimal" step="0.01"></label><label class="f">当天收盘价<input type="number" id="fs-rc" inputmode="decimal" step="0.01"></label><label class="f">次日收盘价（可以以后补）<input type="number" id="fs-rc1" inputmode="decimal" step="0.01"></label></div>
<div style="margin-top:10px"><button class="btn" type="button" id="fs-radd">记一笔</button></div>
<div id="fs-rlist"></div>
<p class="tout small" id="fs-rsum" aria-live="polite"></p>'''},
 ],
 'mistakes': [
  ('个股高开就是强，开盘追进去', '大盘没动、个股独立高开 4% 以上，开盘不卖、拿到收盘平均吃亏 0.7–1.9 个百分点', 'c1', '第一章'),
  ('所有高开都要卖', '有实质利好、板块一起高开、大盘普遍高开时，不算反常', 'c1', '第一章'),
  ('看到开盘急拉就追，怕错过', '几分钟几笔大单拉出的旗杆多半是出货，冲高是卖点不是买点', 'c2', '第二章'),
  ('震荡就是洗盘，拿着不动', '连涨之后高位剧烈震荡是分歧，多是出货；和日线放量一起出现时更要卖', 'c3', '第三章'),
  ('阴跌跌得不多，等等看', '一浪低过一浪就是阴跌，反弹到均价线站不上就撤，今天别急着买回', 'c4', '第四章'),
  ('拉升一回落就卖', '数据上单独用没优势；用来决定卖多少，不当唯一理由', 'c5', '第五章'),
  ('低开高走就是主力护盘', '要看量：越涨量越小，拉到昨收附近往往上不去', 'c6', '第六章'),
  ('课件说“必跌”就一定会跌', '六条法则准确度差别很大：一、二靠得住，三、四有一点用，五、六单独用没优势', 'xu', '序'),
  ('只看分时不看日线', '先看日线有没有见顶类形态或卖出信号，再用分时定在哪一分钟卖', 'c7', '第七章'),
 ],
 'quiz': [
  {'ch': 'xu', 'q': '分时图上的均价线代表什么？', 'o': ['昨天的收盘价', '今天所有成交的平均价，可以看成今天买进来的人的平均成本', '五日均线', '开盘价'], 'a': 1, 'e': '价格在均价线上方，今天买的人整体赚钱。'},
  {'ch': 'xu', 'q': '价格上涨、量却在缩，通常说明什么？', 'o': ['买盘很强', '是少数几笔单子在拉', '马上涨停', '主力在吸筹'], 'a': 1, 'e': '真金白银的上涨，量要跟着放大。'},
  {'ch': 'xu', 'q': '按数据检验，六条法则里最靠得住的是哪两条？', 'o': ['五和六', '一和二', '三和四', '六条一样准'], 'a': 1, 'e': '独立高开 4% 以上、开盘拉旗杆。'},
  {'ch': 'c1', 'q': '法则一说的“反常”是指？', 'o': ['大盘高开、个股也高开', '大盘平开甚至低开，个股却独立高开 4% 以上', '个股低开', '大盘大跌'], 'a': 1, 'e': '事出反常必有妖。'},
  {'ch': 'c1', 'q': '下面哪种高开不算法则一说的“反常”？', 'o': ['没有任何消息的独立高开', '前一晚发布了业绩大幅预增公告', '板块里只有它高开', '连涨后再独立高开'], 'a': 1, 'e': '有实质利好，高开是在消化消息。'},
  {'ch': 'c1', 'q': '全市场数据里，大盘平开或低开、个股高开 4%–6%，开盘拿到收盘平均怎样？', 'o': ['多涨 1%', '少涨约 0.7%', '持平', '多涨 3%'], 'a': 1, 'e': '高开 6%–9.5% 时更差，约 −1.9%。'},
  {'ch': 'c1', 'q': '数据里，高开幅度和收盘表现的关系是？', 'o': ['高开越多越好', '高开越多，开盘不卖越吃亏', '没有关系', '高开 6% 以上最好'], 'a': 1, 'e': '2–4% 约 −0.2%，4–6% 约 −0.7%，6–9.5% 约 −1.9%。'},
  {'ch': 'c1', 'q': '大盘普遍高开 0.5% 以上时，个股小幅高开 2%–4%，数据显示？', 'o': ['平均大跌', '平均略涨（约 +0.2%），比独立高开好', '必然涨停', '必然收绿'], 'a': 1, 'e': '和大盘一起高开不算反常。'},
  {'ch': 'c2', 'q': '“旗杆”是指什么？', 'o': ['尾盘拉升', '开盘后几分钟几笔大单把价格突然拉高，之后掉头', '一整天横盘', '跌停开盘'], 'a': 1, 'e': '分时图上像竖起一根杆子。'},
  {'ch': 'c2', 'q': '旗杆的量通常是什么样子？', 'o': ['全天均匀', '集中在拉升那几分钟，之后迅速萎缩', '尾盘最大', '一直放大'], 'a': 1, 'e': '拉完就走，不是持续买入。'},
  {'ch': 'c2', 'q': '看到旗杆，手里有货的人该怎么做？', 'o': ['加仓追进', '冲高分批卖，最晚回落过半时卖', '一直拿着', '挂跌停价卖'], 'a': 1, 'e': '冲高是卖点不是买点。'},
  {'ch': 'c2', 'q': '旗杆之后出现什么情况可以“另当别论”？', 'o': ['继续缩量下跌', '横住后放量重新站上旗杆顶', '跌破昨收', '尾盘跳水'], 'a': 1, 'e': '说明有新资金接力。'},
  {'ch': 'c2', 'q': '数据检验里，旗杆出现后 10:00 卖掉和拿到次日收盘相比，平均怎样？', 'o': ['卖亏了 1%', '卖对了，拿着平均再少约 0.55%', '完全一样', '拿着多赚 2%'], 'a': 1, 'e': '378 次，卖对的比例约 58%。'},
  {'ch': 'c3', 'q': '盘中剧烈震荡说明什么？', 'o': ['没人交易', '买卖双方分歧严重', '一定涨停', '主力在吸筹'], 'a': 1, 'e': '一会儿大单买、一会儿大单砸。'},
  {'ch': 'c3', 'q': '同样是剧烈震荡，为什么要看位置？', 'o': ['位置不重要', '低位可能是换手，连涨之后的高位多是出货', '高位一定是洗盘', '只看大盘'], 'a': 1, 'e': '先进来的人在卖、后进来的人在接。'},
  {'ch': 'c3', 'q': '分时剧烈震荡的日子，日线上常常是？', 'o': ['缩量小阳线', '放出大量、上下影线都长的K线', '一字板', '停牌'], 'a': 1, 'e': '和日线“放量见顶”一起出现时再卖更稳。'},
  {'ch': 'c3', 'q': '数据检验里，法则三的效果是？', 'o': ['非常强', '有一点用，次日更明显，但样本少', '完全相反', '没有检验'], 'a': 1, 'e': '185 次，次日平均少涨约 0.5%。'},
  {'ch': 'c4', 'q': '阶梯式阴跌的特征是？', 'o': ['高点一个比一个高', '高点一个比一个低、低点也一个比一个低', '一根大阴线', '横盘不动'], 'a': 1, 'e': '像下台阶一样一级一级往下。'},
  {'ch': 'c4', 'q': '阶梯阴跌里最好的卖点在哪？', 'o': ['最低点', '反弹到均价线附近却站不上去时', '收盘前一分钟', '第二天开盘'], 'a': 1, 'e': '每次反弹都到不了上一个高点。'},
  {'ch': 'c4', 'q': '为什么阴跌比一根大阴线更磨人？', 'o': ['跌得更多', '每次跌得不多，持有的人总想等等看，越等越低', '成交量更大', '会停牌'], 'a': 1, 'e': '没有大跌，但一直在跌。'},
  {'ch': 'c4', 'q': '数据检验里，法则四更像什么提醒？', 'o': ['当天必须清仓', '第二天偏弱，今天别急着买回', '明天会涨停', '没有用'], 'a': 1, 'e': '当天差别很小，次日平均少涨约 0.35%。'},
  {'ch': 'c5', 'q': '真正的拉升，量应该怎样？', 'o': ['越往上越小', '越往上越大', '和价格无关', '只在开盘大'], 'a': 1, 'e': '越往上卖的人越多，需要更多买盘接。'},
  {'ch': 'c5', 'q': '“均价线没跟上”说明什么？', 'o': ['今天大部分成交都在下面，只是最后一小段被拉上去', '大家成本都很高', '马上涨停', '均价线算错了'], 'a': 0, 'e': '价格远离均价线 2% 以上。'},
  {'ch': 'c5', 'q': '数据检验里，法则五单独使用的结果是？', 'o': ['非常准', '没有优势：卖掉后拿着平均反而略好', '次日必跌', '没有检验'], 'a': 1, 'e': '994 次，拿到收盘 +0.03%、次日 +0.19%。'},
  {'ch': 'c5', 'q': '本书建议怎么用法则五？', 'o': ['作为唯一卖出理由', '用来决定冲高时多卖还是少卖', '完全不用', '用来买入'], 'a': 1, 'e': '和日线见顶信号、高位一起用时还没检验。'},
  {'ch': 'c6', 'q': '低开高走时，重点看什么？', 'o': ['换手率', '拉升过程中的量能', '市盈率', '新闻'], 'a': 1, 'e': '越涨量越小，往往上不去。'},
  {'ch': 'c6', 'q': '真正健康的低开高走是什么样？', 'o': ['越涨量越小', '一路放量、稳稳站在均价线上方', '拉到昨收就跌', '尾盘才动'], 'a': 1, 'e': '量越来越小是靠惯性在拉。'},
  {'ch': 'c6', 'q': '本书建议把法则六主要当成什么用？', 'o': ['清仓信号', '做T低吸之后卖回去的参考位置', '买入信号', '不用看'], 'a': 1, 'e': '数据上单独用没有优势，样本只有 97 次。'},
  {'ch': 'c7', 'q': '按本书流程，第一步看什么？', 'o': ['分时图', '日线：有没有见顶类量价形态或卖出信号', '新闻', '别人的持仓'], 'a': 1, 'e': '日线决定要不要准备卖，分时决定在哪卖。'},
  {'ch': 'c7', 'q': '9:25 竞价结束，自选股独立高开 5%，大盘平开，按流程应该？', 'o': ['追进', '开盘先卖一部分', '等到尾盘', '什么都不做'], 'a': 1, 'e': '法则一，数据靠得住。'},
  {'ch': 'c7', 'q': '阶梯阴跌卖出之后，什么时候买回？', 'o': ['当天收盘前马上买回', '按做T系统的回补价或止损价，别当天急着买回', '永远不买回', '第二天开盘必买'], 'a': 1, 'e': '数据上阴跌之后第二天偏弱。'},
  {'ch': 'mix', 'q': '为什么要给自己的分时卖出做记录？', 'o': ['应付检查', '攒够二三十次，才知道哪条法则在自己的股票上最准', '为了好看', '没必要'], 'a': 1, 'e': '课件的“必跌”需要你自己的数据来验证。'},
 ],
 'js': r'''
/* 示意分时图 */
function fsRand(seed){let s=seed%2147483647; if(s<=0) s+=2147483646; return()=>{s=s*16807%2147483647; return (s-1)/2147483646}}
const FSK={xu:{s:3},c1:{s:7},c2:{s:11},c3:{s:19},c4:{s:23},c5:{s:29},c6:{s:31}};
function fsSeries(k){
 const N=241, R=fsRand(FSK[k].s), p=[], v=[]; let mark=null, mark2=null, label='';
 for(let i=0;i<N;i++){const t=i/(N-1), n=(R()-0.5); let y, vol;
  if(k==='c1'){y=4.6-4.2*Math.pow(t,0.6)-1.6*t+0.35*Math.sin(i/9); vol=i<8?7-0.6*i:1.1+0.5*R(); mark=1; label='开盘先减仓'}
  else if(k==='c2'){y=i<3?0.3:(i<7?0.3+(i-2)*0.85:(i<20?3.7-0.16*(i-6):1.6-2.8*t+0.25*Math.sin(i/11))); vol=(i>=3&&i<8)?9:(i<20?2.2:0.9+0.5*R()); mark=6; label='旗杆冲高卖'; mark2=30}
  else if(k==='c3'){y=1+3.2*Math.sin(i/6.5)*Math.exp(-t*0.9)-3.2*t; vol=1.5+2.2*Math.abs(Math.cos(i/6.5))*Math.exp(-t*0.5)+0.6*R(); mark=51; label='反弹卖'}
  else if(k==='c4'){const st=Math.floor(i/40), f=(i%40)/40, lv=0.3-0.75*st; y=f<0.25?lv-0.75*f/0.25:(f<0.6?lv-0.75+0.4*(f-0.25)/0.35:lv-0.35-0.2*(f-0.6)/0.4); vol=f<0.25?2.6:1+0.4*R(); mark=103; label='反弹站不上均价线，撤'}
  else if(k==='c5'){y=i<60?0.4+0.2*Math.sin(i/8):(i<76?0.4+(i-60)*0.27:(i<86?4.6-0.06*(i-76):4.0-1.9*(i-86)/154)); vol=i<60?1:(i<66?7-0.4*(i-60):(i<76?3.2-0.25*(i-66):1+0.4*R())); mark=77; label='调头卖'}
  else if(k==='c6'){y=i<4?-3:(i<34?-3+(i-4)*0.15:(i<44?1.5-0.02*(i-34):1.3-2.9*(i-44)/196)); vol=i<10?7-0.5*i:(i<34?2.6-0.06*(i-10):1+0.4*R()); mark=40; label='量缩离场'}
  else {y=0.6+1.2*Math.sin(i/30)+0.4*Math.sin(i/7)-0.6*t; vol=1.6+1.2*Math.abs(Math.sin(i/30))+0.5*R()}
  p.push(y+n*0.18); v.push(Math.max(0.2,vol*(0.8+0.4*R())))}
 return {p,v,mark,mark2,label};
}
function fsDraw(k){
 const el=document.getElementById('fs-fig-'+k); if(!el) return; const S=fsSeries(k), W=640, H=310, top=10, ph=190, vt=215, vh=80, N=S.p.length;
 let num=0, den=0; const avg=S.p.map((x,i)=>{num+=x*S.v[i]; den+=S.v[i]; return num/den});
 const m=Math.max(1.5,...S.p.map(Math.abs),...avg.map(Math.abs))+0.4, X=i=>40+i*(W-90)/(N-1), Y=y=>top+ph/2-y/m*ph/2, vmax=Math.max(...S.v), VY=x=>vt+vh-x/vmax*vh;
 const line=a=>a.map((y,i)=>(i?'L':'M')+X(i).toFixed(1)+' '+Y(y).toFixed(1)).join('');
 let g=`<svg viewBox="0 0 ${W} ${H}" width="100%" xmlns="http://www.w3.org/2000/svg" style="display:block;max-width:${W}px">`;
 [m*0.75,m*0.375,-m*0.375,-m*0.75].forEach(y=>g+=`<line x1="40" x2="${W-50}" y1="${Y(y)}" y2="${Y(y)}" stroke="var(--line)" stroke-width="1"/><text x="${W-46}" y="${Y(y)+4}" font-size="11" fill="${y>0?'var(--red)':'var(--green)'}">${y>0?'+':''}${y.toFixed(1)}%</text>`);
 g+=`<line x1="40" x2="${W-50}" y1="${Y(0)}" y2="${Y(0)}" stroke="var(--mute)" stroke-dasharray="4 4"/><text x="${W-46}" y="${Y(0)+4}" font-size="11" fill="var(--mute)">昨收</text>`;
 [[0,'9:30'],[60,'10:30'],[120,'11:30/13:00'],[180,'14:00'],[240,'15:00']].forEach(([i,t])=>g+=`<text x="${X(i)}" y="${vt-4}" font-size="11" fill="var(--mute)" text-anchor="${i===0?'start':i===240?'end':'middle'}">${t}</text>`);
 g+=`<line x1="${X(120)}" x2="${X(120)}" y1="${top}" y2="${vt+vh}" stroke="var(--line)"/>`;
 S.v.forEach((x,i)=>{const up=i===0?S.p[0]>=0:S.p[i]>=S.p[i-1]; g+=`<rect x="${(X(i)-0.9).toFixed(1)}" y="${VY(x).toFixed(1)}" width="1.8" height="${(vt+vh-VY(x)).toFixed(1)}" fill="${up?'var(--red)':'var(--green)'}" opacity=".8"/>`});
 g+=`<path d="${line(avg)}" fill="none" stroke="#e8a317" stroke-width="1.6"/><path d="${line(S.p)}" fill="none" stroke="var(--ink)" stroke-width="1.4"/>`;
 [S.mark,S.mark2].forEach((i,j)=>{if(i==null) return; const x=X(i), y=Y(S.p[i]); g+=`<path d="M${x-7} ${y-16} L${x+7} ${y-16} L${x} ${y-5} Z" fill="var(--green)"/>`; if(j===0&&S.label) g+=`<text x="${Math.min(W-130,Math.max(44,x+10))}" y="${Math.max(14,y-20)}" font-size="13" font-weight="700" fill="var(--green)">${S.label}</text>`; if(j===1) g+=`<text x="${x+10}" y="${Math.max(14,y-20)}" font-size="12" fill="var(--green)">最晚 10 点</text>`});
 g+=`<text x="44" y="${vt+12}" font-size="11" fill="var(--mute)">量</text></svg>`;
 el.innerHTML=g;
}
Object.keys(FSK).forEach(fsDraw);
/* c1 高开要不要减仓 */
const FSG={flat:[[2,4,-0.19,43.5],[4,6,-0.72,42.6],[6,9.5,-1.87,48.9]],up:[[2,4,0.17,48.3],[4,6,-0.49,41.7],[6,9.5,-2.12,37.9]]};
let fsWhy='none';
function fsG(){const g=+$('#fs-g1').value, m=+$('#fs-g2').value, el=$('#fs-gout'); if(!isFinite(g)||!isFinite(m)){el.textContent='填数字。';return}
 if(g<2){el.innerHTML='<b style="font-size:20px">没有明显高开</b><br><span class="small">法则一管的是高开 4% 以上（2% 以下不算高开）。</span>';return}
 if(g>=9.5){el.innerHTML='<b style="font-size:20px">接近涨停开盘</b><br><span class="small">一字或接近一字，按情绪和龙头地位判断，不属于这条法则。</span>';return}
 const t=(m>=0.5?FSG.up:FSG.flat).find(r=>g>=r[0]&&g<r[1]), stat=`<br><span class="small">历史上${m>=0.5?'大盘普遍高开':'大盘平开或低开'}、个股高开 ${t[0]}%–${t[1]}%：收盘比开盘平均 ${t[2]>0?'+':''}${t[2]}%，收在开盘价上方 ${t[3]}%。</span>`;
 let v;
 if(fsWhy==='news') v='<b style="font-size:20px">有实质利好，不算反常</b><br><span class="small">按消息本身的分量判断；高开后放量站稳均价线可以继续拿。</span>';
 else if(fsWhy==='sector'||m>=0.5) v='<b style="font-size:20px">板块或大盘一起高开</b><br><span class="small">不算“独立高开”。'+(g>=4?'不过高开 4% 以上本身就偏弱，冲高可以卖一小部分。':'可以先看开盘后是否站稳均价线。')+'</span>';
 else if(g>=4) v=`<b style="font-size:20px;color:var(--green)">独立高开 ${g}%：开盘先减仓</b><br><span class="small">${g>=6?'高开 6% 以上，减仓一半以上。':'减仓三分之一到一半，剩下的看能不能站稳均价线。'}</span>`;
 else v='<b style="font-size:20px">独立小幅高开</b><br><span class="small">不到 4%，法则一不要求减仓；开盘后跌破均价线再卖。</span>';
 el.innerHTML=v+stat;}
$('#fs-gwhy').addEventListener('click',e=>{const b=e.target.closest('button'); if(!b) return; fsWhy=b.dataset.k; $$('#fs-gwhy button').forEach(x=>x.setAttribute('aria-pressed',String(x===b))); fsG()});
['fs-g1','fs-g2'].forEach(k=>$('#'+k).addEventListener('input',fsG)); fsG();
/* c2 旗杆 */
function fsFlag(){const t=$$('#fs-flag input').reduce((s,x)=>s+(x.checked?+x.dataset.w:0),0), el=$('#fs-flagout');
 el.innerHTML=t>=6?'<b style="font-size:20px;color:var(--green)">典型旗杆：冲高卖</b><br><span class="small">最晚在回落过半、反抽不过杆顶时卖。数据上这种情形卖掉，次日平均少亏约 0.55%。</span>':t>=4?'<b style="font-size:20px;color:var(--green)">像旗杆：至少卖一部分</b><br><span class="small">10 点前回落过半就把剩下的也处理掉。</span>':t>=2?'<b style="font-size:20px">有点像，再看看</b><br><span class="small">盯住 10 点前能不能站稳；跌回拉升起点就卖。</span>':t<0?'<b style="font-size:20px;color:var(--red)">旗杆被重新站上</b><br><span class="small">有新资金接力，另当别论，不按法则二卖。</span>':'<b style="font-size:20px">不像旗杆</b><br><span class="small">勾选开盘后 20 分钟内看到的情况。</span>';}
$$('#fs-flag input').forEach(x=>x.addEventListener('change',fsFlag)); fsFlag();
/* c3 高位震荡 */
function fsV(){const a=+$('#fs-v1').value, b=+$('#fs-v2').value, c=+$('#fs-v3').value, d=$('#fs-v4').checked, el=$('#fs-vout');
 const high=a>=15, wild=b>=6&&c>=6;
 el.innerHTML=(high&&wild&&d)?'<b style="font-size:20px;color:var(--green)">高位分歧 + 日线放量见顶：卖</b><br><span class="small">两个信号叠在一起，反弹时卖掉大部分。日线放量见顶之后 10 天平均少涨约 1.4%。</span>':(high&&wild)?'<b style="font-size:20px;color:var(--green)">高位剧烈震荡：反弹时减仓</b><br><span class="small">数据上次日平均少涨约 0.5%，样本少；先卖一部分，日线也放量就多卖。</span>':(wild&&!high)?'<b style="font-size:20px">震荡大，但不在高位</b><br><span class="small">前 5 天涨幅不到 15%，可能只是换手，法则三不管这种情形。</span>':high?'<b style="font-size:20px">在高位，震荡还不够剧烈</b><br><span class="small">上午振幅 6% 以上、超过 1% 的 5 分钟K线 6 根以上才算。</span>':'<b style="font-size:20px">不符合法则三</b>';}
['fs-v1','fs-v2','fs-v3'].forEach(k=>$('#'+k).addEventListener('input',fsV)); $('#fs-v4').addEventListener('change',fsV); fsV();
/* c4 阶梯 */
const FSST=[['9:30–10:00',10.32,10.05],['10:00–10:30',10.18,9.96],['10:30–11:00',10.05,9.84],['11:00–11:30',9.95,9.71]];
$('#fs-st').innerHTML=FSST.map((r,i)=>`<label class="f">${r[0]} 最高<input type="number" id="fs-sth${i}" inputmode="decimal" step="0.01" value="${r[1]}"></label><label class="f">${r[0]} 最低<input type="number" id="fs-stl${i}" inputmode="decimal" step="0.01" value="${r[2]}"></label>`).join('');
function fsSt(){const hs=[0,1,2,3].map(i=>+$('#fs-sth'+i).value), ls=[0,1,2,3].map(i=>+$('#fs-stl'+i).value), el=$('#fs-stout');
 if(hs.concat(ls).some(x=>!(x>0))){el.textContent='每格填正数。';return}
 const dh=[0,1,2].filter(i=>hs[i+1]<hs[i]).length, dl=[0,1,2].filter(i=>ls[i+1]<ls[i]).length, below=$('#fs-stv').checked;
 el.innerHTML=(dh===3&&dl===3)?`<b style="font-size:20px;color:var(--green)">阶梯式阴跌${below?'：撤':''}</b><br><span class="small">${below?'反弹到均价线站不上就卖；今天别急着买回，数据上次日平均少涨约 0.35%。':'高低点都在下台阶，但价格还在均价线上方，等它跌破均价线再确认。'}</span>`:(dh>=2&&dl>=2)?'<b style="font-size:20px">接近阶梯</b><br><span class="small">四段里有一段没跟上，继续看下午第一个半小时。</span>':'<b style="font-size:20px">不是阶梯</b><br><span class="small">高点或低点没有逐段下降。</span>';}
$$('#fs-st input').forEach(x=>x.addEventListener('input',fsSt)); $('#fs-stv').addEventListener('change',fsSt); fsSt();
/* c5 拉升无量 */
function fsP(){const a=+$('#fs-p1').value, t=+$('#fs-p2').value, r=+$('#fs-p3').value, d=+$('#fs-p4').value, hi=$('#fs-p5').checked, el=$('#fs-pout');
 const fast=a>=3&&t<=30, thin=r<1, far=d>=2, n=[fast,thin,far].filter(Boolean).length;
 el.innerHTML=n===3?(hi?'<b style="font-size:20px;color:var(--green)">三条都满足、又在高位：调头时卖一半左右</b><br><span class="small">高位叠加的效果还没检验过，按“多卖一点”处理，留一部分看后面。</span>':'<b style="font-size:20px">三条都满足：调头时卖一小部分</b><br><span class="small">数据上单独用这条没有优势（卖掉后拿着平均反而略好），不要卖光。</span>'):n===2?'<b style="font-size:20px">满足两条</b><br><span class="small">不急着卖；跌破均价线再处理。</span>':'<b style="font-size:20px">是健康的拉升</b><br><span class="small">量在跟、均价线在跟，按原计划拿。</span>';}
['fs-p1','fs-p2','fs-p3','fs-p4'].forEach(k=>$('#'+k).addEventListener('input',fsP)); $('#fs-p5').addEventListener('change',fsP); fsP();
/* c6 低开高走 */
function fsL(){const o=+$('#fs-l1').value, n=+$('#fs-l2').value, r=+$('#fs-l3').value, ab=$('#fs-l4').checked, el=$('#fs-lout');
 if(!(o<=-2)){el.innerHTML='<b style="font-size:20px">不是低开</b><br><span class="small">开盘低于昨收 2% 以上才算。</span>';return}
 const up=n-o;
 el.innerHTML=up<4?'<b style="font-size:20px">还没走出来</b><br><span class="small">从开盘拉回不到 4 个点，先看它能不能站上均价线。</span>':r<0.6?`<b style="font-size:20px;color:var(--green)">低开高走，量在萎缩：择机卖</b><br><span class="small">已经拉回 ${up.toFixed(1)} 个点；${n>=-0.5?'到了昨收附近，正是常见的卖点。':'接近昨收或前一天高点时卖。'}做T低吸的这里卖回去。数据上单独用优势不大，别卖光底仓。</span>`:ab?'<b style="font-size:20px;color:var(--red)">放量低开高走，站在均价线上</b><br><span class="small">是健康的收复，可以继续拿。</span>':'<b style="font-size:20px">量还行，但跌回均价线下</b><br><span class="small">再看一会儿，站不回均价线就卖。</span>';}
['fs-l1','fs-l2','fs-l3'].forEach(k=>$('#'+k).addEventListener('input',fsL)); $('#fs-l4').addEventListener('change',fsL); fsL();
/* c7 记录本 */
const FSRN=['','一 独立高开','二 拉旗杆','三 剧烈震荡','四 阶梯阴跌','五 拉升无量','六 低开高走量缩'];
let fsRec=LS.get(P('rec'),[]); if(!Array.isArray(fsRec)) fsRec=[];
const fsToday=new Date(Date.now()+8*3600e3).toISOString().slice(0,10);
function fsRR(){
 $('#fs-rlist').innerHTML=fsRec.length?'<ul class="logl">'+fsRec.slice().reverse().map((r,j)=>{const i=fsRec.length-1-j, a=r.c?(r.c/r.p-1)*100:null, b=r.c1?(r.c1/r.p-1)*100:null;
  return `<li><small>${esc(r.d)}</small>${esc(r.n)} · ${FSRN[r.r]} · 卖 ${r.p}${a!=null?` · 收盘 ${a>0?'+':''}${a.toFixed(1)}%`:''}${b!=null?` · 次日 ${b>0?'+':''}${b.toFixed(1)}%`:` <input type="number" inputmode="decimal" step="0.01" placeholder="次日收盘" data-c1i="${i}" style="width:7em;min-height:32px;border:1px solid var(--line);border-radius:6px;padding:2px 6px;background:var(--bg);color:var(--ink)"> <button class="btn sm" type="button" data-c1="${i}" style="min-height:32px;padding:2px 8px">补上</button>`} <button class="btn sm" type="button" data-del="${i}" style="min-height:32px;padding:2px 8px">删</button></li>`}).join('')+'</ul>':'<p class="small">还没有记录。</p>';
 const by={}; fsRec.forEach(r=>{if(!r.c) return; const x=by[r.r]||(by[r.r]={n:0,ok:0}); x.n++; if(r.c<r.p) x.ok++});
 const ks=Object.keys(by); $('#fs-rsum').textContent=ks.length?'卖对的比例（当天收盘低于卖价）：'+ks.map(k=>`${FSRN[k]} ${by[k].ok}/${by[k].n}`).join('，'):'';}
$('#fs-radd').addEventListener('click',()=>{const n=$('#fs-rn').value.trim(), p=+$('#fs-rp').value, c=+$('#fs-rc').value, c1=+$('#fs-rc1').value; if(!n||!(p>0)) return;
 fsRec.push({d:fsToday,n:n.slice(0,20),r:+$('#fs-rr').value,p,c:c>0?c:null,c1:c1>0?c1:null}); fsRec=fsRec.slice(-200); LS.set(P('rec'),fsRec); ['fs-rn','fs-rp','fs-rc','fs-rc1'].forEach(k=>$('#'+k).value=''); fsRR();});
$('#fs-rlist').addEventListener('click',e=>{const d=e.target.closest('[data-del]'); if(d){fsRec.splice(+d.dataset.del,1); LS.set(P('rec'),fsRec); fsRR(); return}
 const b=e.target.closest('[data-c1]'); if(b){const inp=$(`[data-c1i="${b.dataset.c1}"]`), v=inp?+inp.value:0; if(v>0){fsRec[+b.dataset.c1].c1=v; LS.set(P('rec'),fsRec); fsRR()}}});
fsRR();
''',
}
