#!/usr/bin/env python3
"""quote_core — 引文對底本尋檢之共用核心（只讀）。WO_20261218_BATCH 甲1／丙1。

由 tasks/_handoff/misattrib/survey_quotes.py（WO_20261217_MISATTRIB）修出，改四事：
  1. 底本夾註（<note place="inline">）保留其字；校記等他種 note 仍剔。
  2. 甲本異文：另建「異文緩衝」——<app> 取第一 <rdg> 代 <lem>、<choice> 取 <sic>/<orig> 代 <corr>/<reg>；
     正文緩衝與異文緩衝任一命中即算中（報其 lb）。
  3. 藏別擴至 xml-p5-master 全 30 藏別（4,990 檔）；出處解析亦收 A–ZW 之「冊n號」式。
  4. 異體歸併：兩邊先 NFC，再依異體組折成組首字後比對。異體組借 dharma-research
     scripts/verify_paper_quotes.py 之 SEED_GROUPS（不新造），補 剋尅、吝悋 二組。
"""
import os, re, sys, bisect, glob, collections, functools, unicodedata
from multiprocessing import Pool

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from pin_verify import anchors, cnum          # 只讀借用（錨式解析）

XML_ROOT = os.path.expanduser('~/Projects/tripitaka/xml-p5-master')
VOLS = ['nian', 'dana', 'ksama', 'sila', 'samadhi', 'pranidhana']
MINSEG = 3
MINQ = 6
CANONS = 'A B C CC D F G GA GB I J K L LC M N P S T TX U X Y YP ZS ZW'.split()
CANON_ALT = '|'.join(sorted(CANONS, key=len, reverse=True))

CJK = r'〇㐀-䶿一-鿿豈-﫿\U00020000-\U0003ffff'
NONCJK = re.compile('[^' + CJK + ']')
CJKRUN = re.compile('[' + CJK + ']+')

# ------------------------------------------------------------------ 異體
SEED_GROUPS = """
爲為 眞真 說説 敎教 卽即 旣既 衆眾 黑黒 靑青 淸清 呑吞 塡填 硏研 姸妍 癡痴 鉢缽 迹跡蹟 遍徧 回迴廻 恆恒 峯峰 群羣
床牀 污汙 却卻 册冊 况況 决決 冲沖 凉涼 减減 礙碍 啟啓 綫線 雞鷄 熏薰燻 憐怜 鬪鬥鬭鬦 鄰隣 槃盤 脫脱 稅税 悅悦 銳鋭
閱閲 兌兑 蛻蜕 舉擧 毘毗 鑑鑒 寶宝 法灋 無无 萬万 禮礼 爾尔尒 彌弥 盡尽 亂乱 斷断 繼継 剎刹 淨凈 靜静 爭争 錄録 綠緑
祿禄 晝昼 戶户 牆墻 敘敍叙 姊姉 概槪 黃黄 呂吕 著着 衛衞 偽僞 歎嘆 讚讃 涅湼 證証 慚慙 踊踴 濕溼 祕秘 修脩 蘊薀 裏裡
喫吃 個箇个 祇秖衹 麼麽 於扵 惱悩 處処 實実 圓円 覺覚 學学 體体躰 佛仏 經経 釋釈 歸帰 稱称 戲戯戱 單单 獸獣 譯訳
擇択 澤沢 藏蔵 莊荘 壯壮 將将 狀状 顯顕 濟済 齊斉 齋斎 劍剣 險険 驗験 檢検 儉倹 從従 縱縦 聽聴 德徳 惡悪 亞亜 氣気
來来 麥麦 發発 廢廃 變変 戀恋 對対 傳伝 轉転 團団 圖図 國国 樂楽 藥薬 觀観 權権 歡歓 勸勧 舊旧 曉暁 燒焼 遙遥 搖揺
殘残 淺浅 錢銭 踐践 增増 麤麁 棄弃 總惣総 答荅 臥卧 強强彊 乘乗 虛虚 喻喩 器噐 兔兎 髮髪 效効 疏疎 館舘 鉤鈎 仙僊
凡凢 咒呪 蓋盖 熙煕 攜携 略畧 備俻 隸隷 妒妬 插挿 沉沈 溫温 緣縁 鐵鉄 聰聡 靈霊 醫医 數数 樣様 步歩 涉渉 瀨瀬
剋尅 吝悋
"""


def _fold_table():
    par = {}

    def find(c):
        while par.get(c, c) != c:
            c = par[c]
        return c
    for g in SEED_GROUPS.split():
        g = unicodedata.normalize('NFC', g)
        for c in g[1:]:
            ra, rb = find(g[0]), find(c)
            if ra != rb:
                par[rb] = ra
    return {ord(c): find(c) for c in par}


FOLD = _fold_table()


def fold(s):
    return unicodedata.normalize('NFC', s).translate(FOLD)


def cjk_only(s):
    return fold(NONCJK.sub('', s))


# ------------------------------------------------------------------ 底本
LBRE = re.compile(r'(<lb\b[^>]*/>|<milestone\b[^>]*unit="juan"[^>]*/>)')
TAGRE = re.compile(r'<[^>]+>')
WORKRE = re.compile(r'^(' + CANON_ALT + r')(\d{2,3})n([0-9A-Za-z]{4})([A-Za-z]?)$')


def canon_of(work):
    m = WORKRE.match(work)
    return m.group(1) if m else re.match(r'[A-Z]+', work).group(0)


def xml_path(work):
    c = canon_of(work)
    m = WORKRE.match(work)
    return os.path.join(XML_ROOT, c, c + m.group(2), work + '.xml')


def _app_alt(m):
    s = m.group(0)
    r = re.search(r'<rdg\b[^>]*>(.*?)</rdg>', s, flags=re.S)
    return r.group(1) if r else re.sub(r'</?lem\b[^>]*>', '', s)


def texts_of(path):
    """回 [正文 xml, 異文 xml?]（皆自 <body 起，note 已處置）。"""
    t = open(path, encoding='utf-8').read()
    i = t.find('<body')
    t = t[i:] if i >= 0 else t
    t = re.sub(r'<note\b[^>]*place="inline[^"]*"[^>]*>(.*?)</note>', r'\1', t, flags=re.S)
    t = re.sub(r'<note\b[^>]*>.*?</note>', '', t, flags=re.S)
    out = []
    base = re.sub(r'<rdg\b[^>]*>.*?</rdg>', '', t, flags=re.S)
    base = re.sub(r'<(sic|orig)\b[^>]*>.*?</\1>', '', base, flags=re.S)
    out.append(base)
    if '<rdg' in t or '<sic' in t or '<orig' in t:
        alt = re.sub(r'<app\b[^>]*>.*?</app>', _app_alt, t, flags=re.S)
        alt = re.sub(r'<rdg\b[^>]*>.*?</rdg>', '', alt, flags=re.S)
        alt = re.sub(r'<(corr|reg)\b[^>]*>.*?</\1>', '', alt, flags=re.S)
        out.append(alt)
    return out


def build(t, canon):
    parts = LBRE.split(t)
    buf, n = [], 0
    offs, names, juans = [], [], []
    for k, seg in enumerate(parts):
        if k % 2 == 0:
            x = cjk_only(TAGRE.sub('', seg))
            if x:
                buf.append(x)
                n += len(x)
        elif seg.startswith('<lb'):
            m = re.search(r'\bn="([^"]+)"', seg)
            e = re.search(r'\bed="([^"]+)"', seg)
            if m and (not e or e.group(1) == canon):
                offs.append(n)
                names.append(m.group(1))
        else:
            m = re.search(r'\bn="([^"]+)"', seg)
            juans.append((n, m.group(1) if m else '?'))
    return ''.join(buf), offs, names, juans


def lb_ord(lb):
    m = re.match(r'(\d+)([abc])', lb or '')
    return int(m.group(1)) * 3 + 'abc'.index(m.group(2)) if m else None


class V:
    __slots__ = ('buf', 'offs', 'names', 'juans', 'ords', 'joffs')

    def __init__(self, t, canon):
        self.buf, self.offs, self.names, self.juans = build(t, canon)
        self.ords = [lb_ord(x) for x in self.names]
        self.joffs = [o for o, _ in self.juans]

    def lb_at(self, p):
        i = bisect.bisect_right(self.offs, p) - 1
        return self.names[max(i, 0)] if self.names else '?'

    def ord_at(self, p):
        i = bisect.bisect_right(self.offs, p) - 1
        return self.ords[max(i, 0)] if self.ords else None

    def juan_at(self, p):
        i = bisect.bisect_right(self.joffs, p) - 1
        return self.juans[i][1] if i >= 0 else None

    def occs(self, seg, limit=400):
        out, p = [], self.buf.find(seg)
        while p >= 0 and len(out) < limit:
            out.append(p)
            p = self.buf.find(seg, p + 1)
        return out

    def span(self, ps, pe):
        a, b = self.lb_at(ps), self.lb_at(pe)
        return a if a == b else a + '–' + b


class W:
    """一經之正文緩衝（vs[0]）與異文緩衝（vs[1]，若有）。"""

    def __init__(self, work, path=None):
        c = canon_of(work)
        self.work = work
        self.vs = [V(t, c) for t in texts_of(path or xml_path(work))]


_wcache = collections.OrderedDict()


def load(work):
    if work in _wcache:
        _wcache.move_to_end(work)
        return _wcache[work]
    w = W(work)
    _wcache[work] = w
    while len(_wcache) > 40:
        _wcache.popitem(last=False)
    return w


@functools.lru_cache(maxsize=None)
def catalog(canon):
    by_no, by_vol = {}, {}
    for p in sorted(glob.glob(os.path.join(XML_ROOT, canon, canon + '*', canon + '*.xml'))):
        w = os.path.basename(p)[:-4]
        m = WORKRE.match(w)
        if not m or m.group(1) != canon:
            continue
        by_no.setdefault(m.group(3).upper(), []).append(w)
        by_vol.setdefault(m.group(2), []).append(w)
    return by_no, by_vol


def norm_lb(page):
    m = re.fullmatch(r'(\d{1,4})([abc])(\d{0,2})', page)
    if not m:
        return None
    ln = m.group(3)
    if len(ln) == 1:
        ln = '0' + ln
    return m.group(1).zfill(4) + m.group(2) + ln


ALLFILES = sorted(glob.glob(os.path.join(XML_ROOT, '*', '*', '*.xml')))
# ------------------------------------------------------------------ 出處解析
PLAIN_N = re.compile(r'(?<![A-Za-z0-9])(' + CANON_ALT + r')(\d{2,3})n([0-9A-Z]\d{3})[A-Za-z]?(?![0-9])')
PLAIN = re.compile(r'(?<![A-Za-z0-9])([TX]) ?(\d{3,4})[A-Za-z]?(?![\d.]|n\d|[abc]\d)')
PLAIN_V = re.compile(r'(?<![A-Za-z0-9])([TX]) ?(\d{2}),? No\. ?(\d{3,4})[A-Za-z]?')
BAREPG = re.compile(r'(?<![\d])(\d{3,4}[abc]\d{0,2})(?![\d])')
JUANRE = re.compile(r'^[^。；;「」\n]{0,12}?卷第?([〇零一二三四五六七八九十百上中下\d]+)')


class Src:
    def __init__(self, canon, vol, no, page, juan, desc):
        self.canon, self.vol, self.no, self.page, self.juan, self.desc = canon, vol, no, page, juan, desc
        self.works = []
        self.ord = None
        if page:
            lb = norm_lb(page)
            self.ord = lb_ord(lb) if lb else None
        if no:
            key = no.zfill(4)[:4].upper()
            ws = catalog(canon)[0].get(key, [])
            if vol:
                w2 = [x for x in ws if WORKRE.match(x).group(2).lstrip('0') == vol.lstrip('0')]
                ws = w2 or ws
            self.works = list(ws)
        elif vol:
            self.works = list(catalog(canon)[1].get(vol.zfill(2), []))

    def label(self):
        s = (self.canon or '') + (self.vol or '') + (('n' if self.vol else '') + self.no.zfill(4) if self.no else '')
        if self.page:
            s += '/' + self.page
        if self.juan:
            s += '/卷' + str(self.juan)
        return s


def parse_sources(frags):
    """frags: 文字片段 list。回 Src list。"""
    out, seen = [], set()
    last = None
    for fr in frags:
        an = anchors(fr)
        spans = [(a[0], a[1]) for a in an]
        items = []
        for a in an:
            s, e, canon, vol, no, page, kind = a
            items.append((s, 'a', (canon, vol, no, page)))
        for rx in (PLAIN_V, PLAIN_N, PLAIN):
            for m in rx.finditer(fr):
                if any(not (m.end() <= s or m.start() >= e) for s, e in spans):
                    continue
                if rx is PLAIN_N or rx is PLAIN_V:
                    it = (m.group(1), m.group(2), m.group(3), None)
                else:
                    it = (m.group(1), None, m.group(2), None)
                items.append((m.start(), 'p', it))
                spans.append((m.start(), m.end()))
        items.sort(key=lambda x: x[0])
        for s, kd, (canon, vol, no, page) in items:
            if canon is None:                      # 純頁碼：承前一出處
                if last and last[0] and last[2]:
                    canon, vol, no = last[0], last[1], last[2]
                else:
                    continue
            juan = None
            if not page:
                tl = re.split(r'[。；\n]', fr[s:s + 70])[0]
                mp = BAREPG.search(tl[4:])
                if mp:
                    page = mp.group(1)
            if not page:
                tail = fr[s:s + 40]
                m = JUANRE.search(tail)
                if m:
                    juan = cnum(m.group(1))
            key = (canon, vol, no, page, juan)
            last = (canon, vol, no)
            if key in seen:
                continue
            seen.add(key)
            out.append(Src(canon, vol, no, page, juan, fr[s:s + 24]))
    return out


# ------------------------------------------------------------------ 引串抽取
FNDEF = re.compile(r'^\[\^([^\]]+)\]:\s*(.*)')
MARK = re.compile(r'\[\^([^\]]+)\]')
BRK = r'[（(〔［][^）)〕］]*[）)〕］]'
ELL = r'…+|⋯+|\.{3,}'
SPLIT_Q = re.compile(ELL + '|' + BRK + r'|[A-Za-z][A-Za-z0-9 ,.;:\'’\-]{3,}')
SPLIT_BQ = re.compile(ELL + '|' + BRK + r'|[《〈][^》〉]*[》〉]|[A-Za-z][A-Za-z0-9 ,.;:\'’\-]{3,}')


def segs_of(raw, splitter):
    raw = MARK.sub('', raw)
    pieces = splitter.split(raw)
    segs = []
    total = 0
    for p in pieces:
        c = cjk_only(p)
        total += len(c)
        if len(c) >= MINSEG:
            segs.append(c)
    return segs, total


def quotes_in_line(line, bq):
    """回 [(raw, kind)]。kind: 'q'「」 / 'b' blockquote。"""
    body = re.sub(r'^(?:\s*>\s*)+', '', line) if bq else line
    out = []
    depth, start = 0, None
    for i, ch in enumerate(body):
        if ch in '「『':
            if depth == 0:
                start = i + 1
            depth += 1
        elif ch in '」』' and depth > 0:
            depth -= 1
            if depth == 0:
                out.append((body[start:i], 'q'))
    if bq and not out and CJKRUN.search(body):
        out.append((body, 'b'))
    return out


EN_Q = re.compile(r'“([^”]{30,})”|"([^"\n]{30,})"')


def is_en(f):
    return '/en/' in f or not re.search(r'[一-鿿]', os.path.basename(f))


def target_files(snap):
    fs = []
    for v in VOLS:
        for p in glob.glob(os.path.join(snap, v, '**', '*.md'), recursive=True):
            rel = os.path.relpath(p, snap)
            if re.search(r'/(build|_archive)/', rel) or re.search(r'_PLAN|_STYLE|README\.md$|SILA_EN_ALIGNMENT', rel):
                continue
            if '/papers/' in rel:
                if not re.match(r'P', os.path.basename(rel)):
                    continue
                fs.append((v, rel, 'papers'))
            elif '/book/' in rel:
                fs.append((v, rel, 'book'))
    return sorted(fs)


class Q:
    pass


def scan_file(v, rel, area, snap):
    lines = open(os.path.join(snap, rel), encoding='utf-8').read().split('\n')
    en = is_en(rel)
    # frontmatter
    skip_to = 0
    if lines and lines[0].strip() == '---':
        for j in range(1, len(lines)):
            if lines[j].strip() == '---':
                skip_to = j + 1
                break
    defs = collections.defaultdict(list)
    cur = None
    for i, l in enumerate(lines):
        m = FNDEF.match(l)
        if m:
            cur = m.group(1)
            defs[cur].append(l)
        elif cur and re.match(r'^\s{2,}\S', l):
            defs[cur].append(l)
        else:
            cur = None

    def prev_nb(i):
        j = i - 1
        while j >= 0 and not lines[j].strip():
            j -= 1
        return j

    def next_nb(i):
        j = i + 1
        while j < len(lines) and not lines[j].strip():
            j += 1
        return j if j < len(lines) else None

    res = []        # Q objects
    stat = collections.Counter()
    for i, l in enumerate(lines):
        if i < skip_to or not l.strip():
            continue
        bq = l.lstrip().startswith('>')
        qs = quotes_in_line(l, bq)
        enq = []
        if not qs or True:
            for m in EN_Q.finditer(l):
                g = m.group(1) or m.group(2)
                if not CJKRUN.search(g):
                    enq.append(g)
        if not qs and not enq:
            continue
        if bq and not qs:
            # EN blockquote 純英：旁有出處才計
            pass
        # 脈絡片段
        frags = [l]
        marks = list(MARK.findall(l))
        if bq:
            pj = prev_nb(i)
            if pj is not None and pj >= skip_to:
                frags.append(lines[pj])
                marks += MARK.findall(lines[pj])
            nj = next_nb(i)
            if nj is not None:
                frags.append(lines[nj])
                marks += MARK.findall(lines[nj])
        else:
            pj = prev_nb(i)
            if pj is not None and pj >= skip_to and re.search(r'[：:]\s*(\[\^[^\]]+\])*\s*$', lines[pj]):
                frags.append(lines[pj])
                marks += MARK.findall(lines[pj])
        if FNDEF.match(l):
            marks = [m for m in marks if m != FNDEF.match(l).group(1)]
        for mk in dict.fromkeys(marks):
            for dl in defs.get(mk, []):
                if dl is not l:
                    frags.append(dl)
        srcs = parse_sources(frags)
        for raw, kind in qs:
            splitter = SPLIT_BQ if kind == 'b' or bq else SPLIT_Q
            segs, total = segs_of(raw, splitter)
            q = Q()
            q.vol, q.rel, q.area, q.en, q.line = v, rel, area, en, i + 1
            q.raw = MARK.sub('', raw)
            q.segs, q.total, q.srcs = segs, total, srcs
            q.typ = '腳註定義' if FNDEF.match(l) else ('blockquote' if bq else ('表格' if l.lstrip().startswith('|') else ('標題' if l.lstrip().startswith('#') else '行內「」')))
            res.append(q)
        for g in enq:
            if srcs:
                q = Q()
                q.vol, q.rel, q.area, q.en, q.line = v, rel, area, en, i + 1
                q.raw, q.segs, q.total, q.srcs, q.pure_en = g, [], 0, srcs, True
                q.typ = ''
                res.append(q)
    return res




# ------------------------------------------------------------------ 分類
def try_work(src, work, level, segs):
    """level 'A'：錨窗 ±1 欄／卷內／無錨全經；'B'：全經。正文、異文緩衝各試。回 (lb 跨, 緩衝名) 或 None。"""
    w = load(work)
    for vi, v in enumerate(w.vs):
        chosen = []
        ok = True
        for s in segs:
            oc = v.occs(s)
            if oc and level == 'A':
                if src.ord is not None:
                    lo, hi = src.ord - 1, src.ord + 1
                    oc = [p for p in oc
                          if (v.ord_at(p) is not None and lo <= v.ord_at(p) <= hi)
                          or (v.ord_at(p + len(s) - 1) is not None and lo <= v.ord_at(p + len(s) - 1) <= hi)]
                elif src.juan is not None:
                    oc = [p for p in oc if str(v.juan_at(p)).lstrip('0') == str(src.juan)]
            if not oc:
                ok = False
                break
            if src.ord is not None:
                oc.sort(key=lambda p: abs((v.ord_at(p) or 0) - src.ord))
            chosen.append((oc[0], oc[0] + len(s) - 1))
        if not ok:
            continue
        if len(chosen) > 1:
            sp = '; '.join(v.span(a, b) for a, b in chosen[:4]) + ('…' if len(chosen) > 4 else '')
        else:
            sp = v.span(chosen[0][0], chosen[0][1])
        return sp, ('正文' if vi == 0 else '異文')
    return None


def classify_local(q):
    """回 dict(cls, src, work, lb, note)；cls ∈ 甲／乙／無法解析；None＝所標經不中（待全藏）。"""
    segs = q.segs
    resolvable = [s for s in q.srcs if s.works]
    if not resolvable:
        return dict(cls='無法解析', src='; '.join(s.label() for s in q.srcs), work='', lb='', note='所標經不在底本或不能唯一定經')
    for s in resolvable:
        for wk in s.works:
            r = try_work(s, wk, 'A', segs)
            if r:
                note = [] if r[1] == '正文' else ['異文緩衝命中']
                if s.ord is None and s.juan is None:
                    note.append('無錨無卷，全經命中')
                elif s.ord is None:
                    note.append('無錨，卷內命中')
                if len(resolvable) > 1:
                    note.append('多源')
                return dict(cls='甲', src=s.label(), work=wk, lb=r[0], note='；'.join(note))
    for s in resolvable:
        for wk in s.works:
            r = try_work(s, wk, 'B', segs)
            if r:
                note = [] if r[1] == '正文' else ['異文緩衝命中']
                if len(resolvable) > 1:
                    note.append('多源')
                return dict(cls='乙', src=s.label(), work=wk, lb=r[0], note='；'.join(note))
    return None


# ------------------------------------------------------------------ 全藏
_SEGS = []


def _init(segs):
    global _SEGS
    _SEGS = segs


def pass_file(path):
    work = os.path.basename(path)[:-4]
    try:
        w = W(work, path)
    except Exception as e:
        return work, {'ERR': repr(e)}
    hits = {}
    grams = [{v.buf[i:i + 4] for i in range(len(v.buf) - 3)} for v in w.vs]
    for k, s in enumerate(_SEGS):
        for v, g in zip(w.vs, grams):
            if len(s) >= 4 and (s[:4] not in g or s[-4:] not in g):
                continue
            p = v.buf.find(s)
            if p >= 0:
                hits[k] = v.span(p, p + len(s) - 1)
                break
    return work, hits


def run_pass(segs, files=None, procs=16):
    agg = collections.defaultdict(list)
    errs = []
    with Pool(procs, initializer=_init, initargs=(segs,)) as pool:
        for work, hits in pool.imap_unordered(pass_file, files or ALLFILES, chunksize=8):
            if 'ERR' in hits:
                errs.append((work, hits['ERR']))
                continue
            for k, v in hits.items():
                agg[k].append((work, v))
    return agg, errs
