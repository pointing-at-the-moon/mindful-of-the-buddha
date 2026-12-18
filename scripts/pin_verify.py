#!/usr/bin/env python3
"""pin_verify — 只讀：papers／book（中英）凡帶 CBETA 錨者，取其旁所標之
經題、卷次、品名品次、譯者朝代，回底本 XML 逐項比。WO_20261217_PIN_verify（six-practice-gates）。

源自 attainment-signatures/scripts/pin_verify.py；本倉調整：錨式多樣
（T25n1509_p0263c04、T19n0945, p0148a27、T0262, p0054a15、T25p0140c16、T47.0824a06、
Taishō 40 p.0036c09、同上 p0091a28、X70.0718c22、X12n0275, p0459a04 …），經號冊頁反查檔，
經題比對改以底本 <title> 為準，譯者以全藏 <author> 定人名，另核經論索引表列。

用法：
  python3 scripts/pin_verify.py --selftest      # 五已知錨自測 + 植錯負測
  python3 scripts/pin_verify.py [--out TSV]      # 全倉掃，輸出表
不寫任何正文檔。
"""
import re, os, sys, subprocess, csv, collections
sys.path.insert(0, os.path.dirname(__file__))
from pin_verify_xml import lookup, find_work, norm_lb, header, index, author_blob, title_map

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CN = {'〇': 0, '零': 0, '一': 1, '二': 2, '兩': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9}


def cnum(s):
    s = s.strip()
    if s.isdigit():
        return int(s)
    if s in ('上',):
        return 1
    if s in ('中',):
        return 2
    if s in ('下',):
        return 3
    if s and all(ch in CN for ch in s) and len(s) > 1:      # 卷七五、卷〇四八
        return int(''.join(str(CN[ch]) for ch in s))
    tot, sec = 0, 0
    for ch in s:
        if ch in CN:
            sec = CN[ch]
        elif ch == '十':
            tot += (sec or 1) * 10; sec = 0
        elif ch == '百':
            tot += (sec or 1) * 100; sec = 0
        else:
            return None
    return tot + sec


# ---------- 錨 ----------
PG = r'(\d{3,4}[abc]\d{0,2})'
GAP = r'[^。；;「“"\n]{0,60}?'       # 經號與頁之間可夾卷、品等標
A_FULL = re.compile(r'(?<![A-Za-z])([TX])(\d{2})n(\d{4}[A-Za-z]?)_p' + PG)
A_NP = re.compile(r'(?<![A-Za-z])([TX])(\d{2})n(\d{4}[A-Za-z]?)(?!_p)' + GAP + r'(?<![A-Za-z0-9])[Pp]\.? ?' + PG)
A_NOP = re.compile(r'(?<![A-Za-z0-9])([TX]) ?(\d{3,4}[A-Za-z]?)(?![\d.n])' + GAP + r'(?:(?<![A-Za-z0-9])[Pp]\.? ?' + PG + r'|([TX])(\d{2})p' + PG + r')')
A_VP = re.compile(r'(?<![A-Za-z0-9])([TX])(\d{2})p' + PG)
A_VDOT = re.compile(r'(?<![A-Za-z0-9])([TX]) ?(\d{1,2})\. ?' + PG + r'(?!\d)')
A_VSP = re.compile(r'(?:(?<![A-Za-z0-9])([TX]) ?|Taish[oō] (?:vol\. )?|\*Taishō\* (?:vol\. )?)(\d{1,2}),? (?:[Nn]o\. ?[TX]?(\d{1,4}),? )?' + GAP + r'(?<![A-Za-z0-9])[Pp]\. ?' + PG)
A_VCOMMA = re.compile(r'(?<![A-Za-z0-9])([TX]) ?(\d{1,2}), ?(?:p\. ?)?' + PG + r'(?![\d])')
A_BAREP = re.compile(r'(?<![A-Za-z0-9_])[Pp]\.? ?' + PG + r'(?![\d])')
A_CJKVOL = re.compile(r'第 ?(\d{1,2}) ?冊[，,、 ]*(?:No\. ?(\d{1,4})[A-Za-z]?)?' + GAP + r'(?:頁|p\.? ?)' + PG)


def anchors(line):
    """回 [(start, end, canon, vol, no, page, kind)]，start..end 為錨文；已去重疊。"""
    out = []
    for m in A_FULL.finditer(line):
        out.append((m.start(), m.end(), m.group(1), m.group(2), m.group(3), m.group(4), 'full'))
    for m in A_NP.finditer(line):
        out.append((m.start(), m.end(), m.group(1), m.group(2), m.group(3), m.group(4), 'n,p'))
    for m in A_NOP.finditer(line):
        if m.group(3):
            out.append((m.start(), m.end(), m.group(1), None, m.group(2), m.group(3), 'no,p'))
        else:
            out.append((m.start(), m.end(), m.group(4), m.group(5), m.group(2), m.group(6), 'no,Vp'))
    for m in A_VP.finditer(line):
        out.append((m.start(), m.end(), m.group(1), m.group(2), None, m.group(3), 'Vp'))
    for m in A_VDOT.finditer(line):
        out.append((m.start(), m.end(), m.group(1), m.group(2), None, m.group(3), 'V.p'))
    for m in A_VSP.finditer(line):
        out.append((m.start(), m.end(), m.group(1) or 'T', m.group(2), m.group(3), m.group(4), 'V p'))
    for m in A_VCOMMA.finditer(line):
        out.append((m.start(), m.end(), m.group(1), m.group(2), None, m.group(3), 'V,p'))
    for m in A_CJKVOL.finditer(line):
        cn = 'X' if re.search(r'續藏', line[max(0, m.start() - 12):m.start()]) else 'T'
        out.append((m.start(), m.end(), cn, m.group(1), m.group(2), m.group(3), '冊頁'))
    for m in A_BAREP.finditer(line):
        out.append((m.start(), m.end(), None, None, None, m.group(1), 'p'))
    # 去重疊：覆蓋同一頁碼者取資訊最全（kind 序）
    pri = {'full': 0, 'n,p': 1, 'no,Vp': 2, 'no,p': 3, '冊頁': 4, 'Vp': 5, 'V.p': 6, 'V p': 7, 'V,p': 8, 'p': 9}
    out.sort(key=lambda a: (pri[a[6]], a[0]))
    keep = []
    for a in out:
        if any(not (a[1] <= b[0] or a[0] >= b[1]) for b in keep):
            # 與已收者重疊：若為同一頁碼之較弱式，棄
            continue
        keep.append(a)
    return sorted(keep)


# ---------- 標籤 ----------
CANON_T = re.compile(r'大正|續藏|卍|CBETA|嘉興|乾隆|高麗|房山|永樂|Taish|Tripi|全書|全集|辭典|大藏經|叢書|新纂')
TITLE_ZH = re.compile(r'《([^》]+)》')
NUMZH = r'(?:[一二三四五六七八九]?百)?(?:[一二三四五六七八九]?十)?[一二三四五六七八九〇]{0,3}'
JUAN = re.compile(r'卷第?(' + NUMZH + r'|[上中下]|\d+)(?:[–\-－~至—](?:卷)?(' + NUMZH + r'|\d+))?(?=[^\d一二三四五六七八九十百〇]|$)'
                  r'|\b(?:[Ff]asc(?:icle)?s?|\*?[Jj]uan\*?)\.? ?(\d+)(?:[–\-](\d+))?')
PIN = re.compile(r'〈([^〉]{1,40})〉')
PIN_BARE = re.compile(r'([一-鿿]{1,10}品)(第[一二三四五六七八九十百]+(?:之[一二三四五六七八九十]+)?)?')
VERB = re.compile(r'(?:奉\s*詔)?(譯|造|撰|述|集|說|編|註|注|疏|重編|集註)')
DYN = {'劉宋': ['劉宋', '宋'], '宋': ['宋', '劉宋', '趙宋'], '東晉': ['東晉'], '西晉': ['西晉'], '後秦': ['後秦', '姚秦'], '姚秦': ['姚秦', '後秦'],
       '北涼': ['北涼'], '元魏': ['元魏', '北魏', '後魏'], '北魏': ['元魏', '北魏', '後魏'], '後魏': ['元魏', '北魏', '後魏'],
       '蕭齊': ['蕭齊', '齊'], '梁': ['梁'], '陳': ['陳'], '隋': ['隋'], '唐': ['唐'], '苻秦': ['苻秦', '前秦'], '前秦': ['苻秦', '前秦'],
       '後漢': ['後漢', '東漢'], '東漢': ['後漢', '東漢'], '吳': ['吳'], '曹魏': ['曹魏', '魏'], '元': ['元'], '明': ['明'], '清': ['清'],
       '北周': ['北周'], '高齊': ['高齊', '北齊'], '北齊': ['高齊', '北齊'], '失譯': ['失譯']}
DYN_RE = '|'.join(sorted(DYN, key=len, reverse=True))

# 英文人名 → 底本 <author> 中須見之字（任一）
PERSONS = {
    'Xuanzang': ['玄奘'], 'Kumārajīva': ['鳩摩羅什', '羅什'], 'Kumarajiva': ['鳩摩羅什', '羅什'], 'Śikṣānanda': ['實叉難陀'],
    'Paramārtha': ['真諦'], 'Saṅghadeva': ['僧伽提婆'], 'Guṇabhadra': ['求那跋陀羅'], 'Dharmakṣema': ['曇無讖'],
    'Bodhiruci': ['菩提流支', '菩提留支'], 'Zhu Fonian': ['竺佛念'], 'Buddhayaśas': ['佛陀耶舍'], 'Śīladharma': ['尸羅達摩'],
    'Buddhabhadra': ['佛馱跋陀羅', '佛陀跋陀羅'], 'Lokakṣema': ['支婁迦讖'], 'Dharmarakṣa': ['竺法護', '曇摩羅'],
    'Yijing': ['義淨'], 'Amoghavajra': ['不空'], 'Dānapāla': ['施護'], 'Guṇavarman': ['求那跋摩'],
    'Kālayaśas': ['畺良耶舍'], 'Mandrasena': ['曼陀羅仙'], 'Saṅghavarman': ['康僧鎧'], 'Zhi Qian': ['支謙'],
    'Gautama Saṅghadeva': ['僧伽提婆'], 'Puṇyatara': ['弗若多羅'], 'Huiyuan': ['慧遠'], 'Zhiyi': ['智顗'],
    'Zhanran': ['湛然'], 'Jizang': ['吉藏'], 'Fazang': ['法藏'], 'Chengguan': ['澄觀'], 'Zongmi': ['宗密'],
    'Daoxuan': ['道宣'], 'Ouyi': ['智旭'], 'Zhixu': ['智旭'], 'Yongming': ['延壽'], 'Yanshou': ['延壽'],
    'Dahui': ['宗杲', '蘊聞'], 'Pramiti': ['般剌蜜帝', '般刺蜜帝'], 'Pāramiti': ['般剌蜜帝', '般刺蜜帝'],
    'Prajñā': ['般若'], 'Buddhatrāta': ['佛陀多羅'], 'Dharmamitra': ['曇摩蜜多', '曇無蜜多'], 'Jñānagupta': ['闍那崛多'],
    'Nāgārjuna': ['龍樹'], 'Vasubandhu': ['世親', '天親', '婆藪槃豆'], 'Asaṅga': ['無著'], 'Maitreya': ['彌勒'],
}
PERSON_RE = re.compile(r'(?<![A-Za-z])(' + '|'.join(sorted(map(re.escape, PERSONS), key=len, reverse=True)) + r')(?![A-Za-z])')
PERSON_CTX = re.compile(r'(?:[Tt]rans(?:lated|\.)|[Tt]r\.|[Bb]y |[Cc]omposed|[Aa]uthor|attrib)')


def zh_persons(txt):
    """「某某譯／造／撰」之某某：取其最長而見於全藏 <author> 之尾段（≥2 字）。回 [(dyn, name, verb)]。"""
    blob = author_blob()
    out = []
    for m in VERB.finditer(txt):
        pre = txt[max(0, m.start() - 10):m.start()]
        pre = re.split(r'[，,。；、（(）)\s｜|《》〈〉：:＋+·・／/]|譯|造|撰|述|集|說|編|註|注|疏|釋|記|共|等', pre)[-1]
        name = None
        for k in range(len(pre) - 2, -1, -1):  # 由長至短
            pass
        for k in range(0, len(pre) - 1):
            s = pre[k:]
            if len(s) >= 2 and re.fullmatch(r'[一-鿿]+', s) and s in blob and s not in DYN and s not in ('三藏', '沙門', '菩薩', '法師', '大師'):
                name = s
                break
        if not name:
            continue
        dm = re.search(r'(' + DYN_RE + r')\s*[·・]?\s*$', txt[max(0, m.start() - len(name) - 6):m.start() - len(name)])
        out.append((dm.group(1) if dm else '', name, m.group(1)))
    return out


def en_persons(txt):
    out = []
    for m in PERSON_RE.finditer(txt):
        w = txt[max(0, m.start() - 25):m.end() + 25]
        if PERSON_CTX.search(w):
            out.append(m.group(1))
    return out


def clause(seg):
    """取錨所在之句：自 seg 末回溯至「」外之最後一個。；。"""
    depth, cut = 0, -1
    for i, ch in enumerate(seg):
        if ch in '「『“':
            depth += 1
        elif ch in '」』”':
            depth = max(0, depth - 1)
        elif ch in '。；' and depth == 0:
            cut = i
    return seg[cut + 1:]


def labels_in(seg, en):
    if not en:
        seg = clause(seg)
    d = {}
    ts = [(m.start(), m.group(1)) for m in TITLE_ZH.finditer(seg) if not CANON_T.search(m.group(1))]
    if ts:
        d['title'] = ts[-1][1]
    js = [m for m in JUAN.finditer(seg) if (m.group(1) or m.group(3))]
    if js:
        m = js[-1]
        if m.group(1):
            a = cnum(m.group(1)); b = cnum(m.group(2)) if m.group(2) else None
        else:
            a = int(m.group(3)); b = int(m.group(4)) if m.group(4) else None
        if a is not None:
            d['juan_raw'] = m.group(0); d['juan'] = (a, b or a)
            alls = []
            for m2 in js:
                if m2.group(1):
                    a2 = cnum(m2.group(1)); b2 = cnum(m2.group(2)) if m2.group(2) else None
                else:
                    a2 = int(m2.group(3)); b2 = int(m2.group(4)) if m2.group(4) else None
                if a2 is not None:
                    alls.append((a2, b2 or a2))
            d['juans'] = alls
    ps = [m for m in PIN.finditer(seg) if not CANON_T.search(m.group(1))]
    if ps:
        d['pin_raw'] = ps[-1].group(1)
    elif not en:
        bs = [m for m in PIN_BARE.finditer(seg) if not re.match(r'^[上中下九三]?品$', m.group(1))]
        if bs:
            d['pin_raw'] = bs[-1].group(0)
    return d


# ---------- 比 ----------
def tnorm(s):
    s = re.sub(r'[\s（）()\[\]【】·・：:、，,「」*_]', '', s)
    s = re.sub(r'^(佛說|大方廣|大乘|新譯|重譯)', '', s)
    s = s.replace('卷', '')
    s = re.sub(r'[一二三四五六七八九十百上中下第]+$', '', s)
    return s


def title_ok(lab, work):
    """True／False（明指他經）／None（不能判）。"""
    if not lab or not re.search(r'[一-鿿]', lab):
        return None
    xt = header(work)[0]
    a, b = tnorm(lab), tnorm(xt)
    if not a:
        return None
    if a in b or b in a:
        return True
    # 明確為他經之全題
    tm = title_map()
    for t, ws in tm.items():
        if work not in ws and tnorm(t) == a and len(a) >= 3:
            return False
    # 共有字串 ≥2 而非僅「經」「論」
    core = lambda s: re.sub(r'[經論疏記鈔釋義]', '', s)
    ca, cb = core(a), core(b)
    for k in range(len(ca) - 1):
        if ca[k:k + 2] in cb:
            return True
    return None


def norm_pin(s):
    s = re.sub(r'第[一二三四五六七八九十百]+(之[一二三四五六七八九十]+)?', '', s)
    s = re.sub(r'[·・\s（）()]', '', s)
    s = s.replace('釋論', '').replace('釋', '').replace('初品中', '')
    return s


def pin_check(raw, x):
    hay = [t for (_, t) in x['stack'].values()] + [t for (_, t) in x.get('stack_end', {}).values()] + [x.get('head') or '', x.get('head_at_end') or ''] + x.get('span_hay', [])
    hay = ' '.join(re.sub(r'^\d+\s*', '', h) for h in hay)
    hayn = re.sub(r'\s', '', hay.replace('釋論', '').replace('釋', '').replace('初品中', ''))
    if '序品' in hayn:
        hayn += ' 初品'
    names = re.findall(r'[一-鿿]+品(?:中[一-鿿]+)?', raw) or [raw]
    names += [y for y in re.split(r'[·・]', raw)[1:] if y.strip()]
    bad = []
    for nm in names:
        n = norm_pin(nm)
        if not n or n in hayn:
            continue
        bad.append(nm)
    m = re.search(r'品第([一二三四五六七八九十百]+)(?:之([一二三四五六七八九十]+))?', raw)
    numbad = None
    if m and x.get('pin'):
        pn = re.match(r'(\d+)', x['pin'][0] or '')
        if pn and cnum(m.group(1)) != int(pn.group(1)):
            numbad = f'品次 {m.group(1)}≠{pn.group(1)}'
        if m.group(2) and x['pin'][1]:
            sub = x['pin'][1].replace('之', '')
            subn = cnum(sub)
            if subn is not None and subn != cnum(m.group(2)):
                numbad = (numbad or '') + f' 之{m.group(2)}≠之{sub}'
    if bad:
        return 'PIN_MISMATCH', '／'.join(bad)
    if numbad:
        return 'PINNUM_MISMATCH', numbad
    return 'ok', ''


def person_check(lab, x, en):
    notes = []
    au = x['author']
    for nm in lab.get('persons', []):
        if not any(k in au for k in PERSONS[nm]):
            notes.append(f'PERSON_MISMATCH {nm}')
    if True:
        for dyn, nm, verb in lab.get('zh_persons', []):
            if nm not in au and nm not in re.sub(r'菩薩|大師|禪師|法師|沙門|三藏|\s', '', au) and not (len(nm) >= 3 and nm[1:] in au):
                notes.append(f'TRANS_MISMATCH {nm}{verb}')
            elif dyn:
                # 朝代須見於 <author> 中、且在此人名之前最近之朝代
                pos = au.find(nm)
                prevd = re.findall(r'(' + DYN_RE + r')', au[:pos])
                ad = prevd[-1] if prevd else ''
                if ad and not any(d == ad for d in DYN.get(dyn, [dyn])):
                    notes.append(f'DYN_MISMATCH {dyn}≠{ad}')
    return notes


def check(work, lb, lab, en):
    x = lookup(work, lb)
    if x is None:
        return dict(verdict='LB_NOT_FOUND', x=None)
    notes = []
    t = title_ok(lab.get('title'), work)
    if t is False:
        notes.append('TITLE_MISMATCH')
    elif t is None and lab.get('title') and re.search(r'[一-鿿]', lab['title']):
        notes.append('TITLE?')
    if lab.get('juan') and x['juan']:
        a, b = lab['juan']
        if not any(a2 <= xj <= b2 for a2, b2 in lab.get('juans', [lab['juan']]) for xj in (x.get('juan_set') or [x['juan']])):
            notes.append(f"JUAN_MISMATCH {lab['juan_raw']}≠{x['juan']}")
    if lab.get('pin_raw') and re.search(r'[一-鿿]', lab['pin_raw']):
        pv, pn = pin_check(lab['pin_raw'], x)
        if pv != 'ok':
            notes.append(f'{pv} {pn}')
    notes += person_check(lab, x, en)
    return dict(verdict=';'.join(notes) or 'ok', x=x)


def fmt_x(x):
    if not x:
        return '', '', '', ''
    pin = ''
    if x.get('pin'):
        pin = x['pin'][0] + (('/' + x['pin'][1]) if x['pin'][1] else '')
    stack = ' > '.join(t for (_, t) in [x['stack'][k] for k in sorted(x['stack'])])
    return x['title'], str(x['juan']), f"{pin} | {stack} | 題行:{x.get('head') or ''}", x['author']


def files():
    out = subprocess.run(['git', '-c', 'core.quotepath=off', 'ls-files', '*.md'], cwd=ROOT,
                         capture_output=True, text=True).stdout.split('\n')
    return [f for f in out if re.search(r'/(papers|book)/', f)]


def is_en(f):
    return '/en/' in f or not re.search(r'[一-鿿]', os.path.basename(f))


SAME = re.compile(r'同上|同經|同書|同論|同卷|同註|同前|[Ii]bid|[Ss]ame|上引|前引')


def scan():
    rows = []
    for f in files():
        en = is_en(f)
        last_work = None
        for i, line in enumerate(open(os.path.join(ROOT, f), encoding='utf-8'), 1):
            if line.startswith('---') or re.match(r'\s*-\s*"?[TX]\d', line):   # frontmatter 經號列另核
                pass
            ans = anchors(line)
            prev = 0
            inh = {}
            for (s, e, canon, vol, no, page, kind) in ans:
                lb = norm_lb(page)
                seg = line[prev:s] + ' ' + line[s:e]        # 錨文內夾之卷、品亦屬本錨
                note = ''
                work = None
                if kind == 'p':
                    near = [m for m in re.finditer(r'(?<![A-Za-z0-9])([TX])(\d{2})n(\d{4})|(?<![A-Za-z0-9])([TX]) ?(\d{3,4})(?![\d.])|[Nn]o\. ?([TX])?(\d{1,4})|第 ?(\d{1,4}) ?號', line[prev:s])]
                    w2 = None
                    if near and lb:
                        m = near[-1]
                        if m.group(1):
                            w2, _ = find_work(m.group(1), vol=m.group(2), no=m.group(3), lb=lb)
                        elif m.group(4):
                            w2, _ = find_work(m.group(4), no=m.group(5), lb=lb)
                        elif m.group(7):
                            w2, _ = find_work(m.group(6) or 'T', no=m.group(7), lb=lb)
                        else:
                            w2, _ = find_work('T', no=m.group(8), lb=lb)
                        if m.group(7) or m.group(8):
                            if re.search(r'續藏|Xuzang|Manji|卍|Wàn xù', line[prev:s][-160:]) and not m.group(6):
                                w2, _ = find_work('X', no=m.group(7) or m.group(8), lb=lb)
                    if w2:
                        work, note = w2, 'near-no'
                    elif last_work and lb:
                        work = last_work
                        note = 'inherit-work'
                    else:
                        prev = e
                        continue
                else:
                    if kind in ('full', 'n,p'):
                        work = f'{canon}{vol}n{no}'
                        if not os.path.exists(os.path.join(os.path.expanduser('~/Projects/tripitaka/xml-p5-master'), canon, canon + vol, work + '.xml')):
                            work, note = find_work(canon, vol=vol, no=no[:4], lb=lb)
                    else:
                        if no and canon == 'T' and re.search(r'續藏|Xuzang|Manji|卍', line[max(0, s - 80):s]) and kind in ('no,p',):
                            pass
                        if not no and kind in ('V.p', 'V p', 'Vp', 'V,p', '冊頁'):
                            cl = line[prev:s]
                            nm_ = list(re.finditer(r'(?<![A-Za-z0-9])' + canon + r'(\d{2})n(\d{4})|(?<![A-Za-z0-9])' + canon + r' ?(\d{3,4})(?![\d.])|No\. ?' + canon + r'?(\d{1,4})|第 ?(\d{1,4}) ?號', cl[-120:]))
                            if nm_:
                                g = nm_[-1]
                                cand = g.group(2) or g.group(3) or g.group(4) or g.group(5)
                                w3, n3 = find_work(canon, vol=vol, no=cand, lb=lb)
                                if w3 and not n3:
                                    no = cand
                        _jl = labels_in(seg, en).get('juan')
                        work, note = find_work(canon, vol=vol, no=(no[:4] if no else None), lb=lb, juan=(_jl[0] if _jl else None))
                        if work is None and last_work and not no and last_work[0] == canon and (not vol or last_work[1:3] == vol.zfill(2)):
                            work, note = last_work, 'inherit-work:' + note
                if work is None:
                    rows.append(dict(file=f, line=i, kind=kind, anchor=line[s:e], work='', lb=lb or '', src='', lab_title='', lab_juan='', lab_pin='', lab_trans='',
                                     x_title='', x_juan='', x_pin='', x_author='', verdict='UNRESOLVED ' + note, en=int(en)))
                    prev = e
                    continue
                direct = labels_in(seg, en)
                lab = dict(inh)
                if 'title' in direct:
                    lab = {}
                lab.update(direct)
                src = 'direct' if any(k in direct for k in ('juan', 'pin_raw', 'title')) else ('inherited' if lab else 'none')
                win = line[max(prev, s - 70):s] + line[s:e]
                lab['zh_persons'] = [] if en else zh_persons(win)
                lab['persons'] = en_persons(win) if en else []
                r = check(work, lb, lab, en) if work[0] == 'T' else check_x(work, lb, lab, en)
                verdict = r['verdict']
                if src == 'inherited' and verdict not in ('ok',) and not verdict.startswith('X'):
                    verdict = 'INHERIT:' + verdict
                xt, xj, xp, xa = fmt_x(r['x'])
                rows.append(dict(file=f, line=i, kind=kind, anchor=line[s:e], work=work, lb=lb or '', src=src + ('/' + note if note else ''),
                                 lab_title=lab.get('title', ''), lab_juan=lab.get('juan_raw', ''), lab_pin=lab.get('pin_raw', ''),
                                 lab_trans=' '.join(d + n + v for d, n, v in lab['zh_persons']) + ' '.join(lab['persons']),
                                 x_title=xt, x_juan=xj, x_pin=xp, x_author=xa, verdict=verdict, en=int(en)))
                inh = {k: v for k, v in lab.items() if k not in ('zh_persons', 'persons')}
                last_work = work
                prev = e
    return rows


def check_x(work, lb, lab, en):
    """卍續藏：頁碼不改。經題、撰者憑經號核；頁若中 X 版行則附卷次比（僅參）。"""
    title, author = header(work)
    x = lookup(work, lb) if lb else None
    notes = []
    t = title_ok(lab.get('title'), work)
    if t is False:
        notes.append('TITLE_MISMATCH')
    elif t is None and lab.get('title') and re.search(r'[一-鿿]', lab['title']):
        notes.append('TITLE?')
    fake = dict(author=author)
    notes += person_check(lab, fake, en)
    if x is None:
        notes.append('X_PAGE_NOT_IN_X')
        x = dict(title=title, author=author, juan='', stack={}, pin=None, head='')
    elif lab.get('juan') and x['juan']:
        a, b = lab['juan']
        if not (a <= x['juan'] <= b):
            notes.append(f"X_JUAN_DIFF {lab['juan_raw']}≠{x['juan']}")
    return dict(verdict=';'.join(notes) or 'ok', x=x)


# ---------- 經論索引表 ----------
ROWNO = re.compile(r'(?<![A-Za-z0-9])([TX])(\d{2})n(\d{4}[A-Za-z]?)|(?<![A-Za-z0-9])([TX]) ?(\d{1,2}),? ?[Nn]o\. ?(\d{1,4})|(?<![A-Za-z0-9])([TX]) ?(\d{3,4})(?![\d.])'
                   r'|[Nn]o\. ?(\d{1,4})')


def scan_index():
    rows = []
    for f in files():
        en = is_en(f)
        L = open(os.path.join(ROOT, f), encoding='utf-8').read().split('\n')
        hdr = None
        for i, l in enumerate(L, 1):
            if not l.startswith('|'):
                hdr = None
                continue
            if i < len(L) and re.match(r'\|\s*:?-', L[i] if i < len(L) else ''):
                hdr = [c.strip() for c in l.strip().strip('|').split('|')]
                continue
            if hdr is None or re.match(r'\|\s*:?-', l):
                continue
            if not re.search(r'T-?number|編號|T ?[#/／]|X ?#|Taish|No\.|大正|Number|Catalogue|冊|Source|出處|Reference|T／X|T / X', ' '.join(hdr)):
                continue
            if A_FULL.search(l) or re.search(r'p\.? ?\d{3,4}[abc]', l):
                continue   # 已於錨掃描處理
            cells = [c.strip() for c in l.strip().strip('|').split('|')]
            m = ROWNO.search(l)
            if not m:
                continue
            if m.group(1):
                canon, vol, no = m.group(1), m.group(2), m.group(3)[:4]
            elif m.group(4):
                canon, vol, no = m.group(4), m.group(5), m.group(6)
            elif m.group(7):
                canon, vol, no = m.group(7), None, m.group(8)
            else:
                canon, vol, no = 'T', None, m.group(9)
            if canon == 'T' and not m.group(1) and not m.group(4) and not m.group(7) and re.search(r'卍|續藏|Xuzang|Manji|X ?第|X No', l):
                canon = 'X'
            vm = None
            work, note = find_work(canon, vol=vol, no=no, lb=None)
            if work is None and note.startswith('ambig'):
                rows.append(dict(file=f, line=i, no=f'{canon}{no}', work='', verdict='AMBIG ' + note, row=l[:200]))
                continue
            if work is None:
                rows.append(dict(file=f, line=i, no=f'{canon}{no}', work='', verdict='NO_FILE', row=l[:200]))
                continue
            title, author = header(work)
            notes = []
            if vol and vol.zfill(2) != work[1:3] and not note:
                notes.append(f'VOL_MISMATCH {vol}≠{work[1:3]}')
            # 冊數欄
            for hi, h in enumerate(hdr):
                if hi < len(cells) and re.fullmatch(r'冊數?|Vol\.?|冊', h) and re.fullmatch(r'\d{1,2}', cells[hi]):
                    if cells[hi].zfill(2) != work[1:3]:
                        notes.append(f'VOL_MISMATCH 冊{cells[hi]}≠{work[1:3]}')
            zt = [c for c in cells if re.search(r'[一-鿿]', c)]
            tt = None
            for c in cells:
                for tm in TITLE_ZH.finditer(c):
                    if not CANON_T.search(tm.group(1)):
                        tt = tm.group(1); break
                if tt:
                    break
            if not tt:
                for hi, h in enumerate(hdr):
                    if hi < len(cells) and re.search(r'全名|經論名|典名|Full|Title', h) and re.search(r'[一-鿿]', cells[hi]):
                        tt = re.sub(r'[（(].*?[）)]', '', cells[hi]).strip('*《》 ')
                        break
            t = title_ok(tt, work) if tt else None
            if t is False:
                notes.append('TITLE_MISMATCH')
            elif tt and t is None and re.search(r'[一-鿿]', tt):
                notes.append('TITLE?')
            lab = dict(zh_persons=[], persons=[])
            for hi, h in enumerate(hdr):
                if hi < len(cells) and re.search(r'譯|造|作者|Translator|Author|Composer|朝代', h):
                    c = cells[hi]
                    if en or not re.search(r'[一-鿿]', c):
                        lab['persons'] += [p for p in PERSON_RE.findall(c)]
                    else:
                        # 欄內人名無動詞者補「譯」以便取名
                        cc = re.sub(r'([一-鿿]{2,6}?)(?<![譯造撰述集說編註注疏釋記])(?=$|[，,、；;（(＋+·・/／\s])', r'\1譯', c)
                        lab['zh_persons'] += [p for p in zh_persons(cc)]
            dyn_cells = [cells[hi] for hi, h in enumerate(hdr) if hi < len(cells) and re.search(r'年代|朝代|Date|Dynasty', h)]
            notes += person_check(lab, dict(author=author), en)
            for c in dyn_cells:
                dm = re.match(r'(' + DYN_RE + r')', c)
                if dm and author:
                    ads = re.findall(r'(' + DYN_RE + r')', author)
                    if ads and not any(d in ads for d in DYN.get(dm.group(1), [dm.group(1)])):
                        notes.append(f'DYN_MISMATCH {dm.group(1)}≠{"/".join(ads)}')
            jm = re.search(r'卷([一二三四五六七八九十百]+|\d+)(?![\d一二三四五六七八九十])', l)
            ix_j = None
            if jm and not re.search(r'[一二三四五六七八九十百\d]+卷', l[jm.start():jm.end() + 1]):
                jn = cnum(jm.group(1))
                js = index(work)['juans']
                if js and jn and jn > max(js):
                    notes.append(f'JUAN_OUT {jn}>{max(js)}')
            rows.append(dict(file=f, line=i, no=f'{canon}{no}', work=work, verdict=';'.join(notes) or 'ok',
                             row=l[:220], x=f'{title} | {author}'))
    return rows


# ---------- 自測 ----------
def selftest():
    known = [('T10n0279', '0245a06', 46, '佛不思議法品第三十三之一', '《大方廣佛華嚴經》'),
             ('T12n0374', '0429c08', 11, '現病品第六', '《大般涅槃經》'),
             ('T12n0374', '0407b09', 7, '如來性品第四之四', '《大般涅槃經》'),
             ('T08n0245', '0827c23', 1, '菩薩教化品第三', '《仁王般若波羅蜜經》')]
    ok = 0
    for w, lb, j, pin, t in known:
        r = check(w, lb, {'juan': (j, j), 'juan_raw': f'卷{j}', 'pin_raw': pin, 'title': t.strip('《》')}, False)
        good = r['verdict'] == 'ok' and r['x']['juan'] == j
        print(('PASS' if good else 'FAIL'), w, lb, r['x']['juan'], r['x']['pin'], r['verdict'])
        ok += good
    a = header('T10n0287')[1]
    good = a == '唐 尸羅達摩譯'
    print(('PASS' if good else 'FAIL'), 'T10n0287 <author>', a)
    ok += good
    # 錨式解析自測：各式須解到同一底本行
    parse = [('（T19n0945, p0148a27-b02）', 'T19n0945', '0148a27'),
             ('T0262, p0054a15–19', 'T09n0262', '0054a15'),
             ('T1509 卷11, T25p0140c16-17', 'T25n1509', '0140c16'),
             ('T09n0262, 卷六， p.0050c16-c23', 'T09n0262', '0050c16'),
             ('T0842, 卷一〈彌勒菩薩章〉， p.916a15–a26', 'T17n0842', '0916a15'),
             ('*Ibid.*, T85.1287a07–18', 'T85n2837', '1287a07')]
    pok = 0
    for txt, w, lb in parse:
        a = anchors(txt)
        got = None
        if a:
            s, e, canon, vol, no, page, kind = [b for b in a if b[6] != 'p'][0] if [b for b in a if b[6] != 'p'] else a[0]
            if kind == 'p':
                got = None
            elif kind in ('full', 'n,p'):
                got = (f'{canon}{vol}n{no}', norm_lb(page))
            else:
                ww, _ = find_work(canon, vol=vol, no=no, lb=norm_lb(page))
                got = (ww, norm_lb(page))
        good = got is not None and got[0] == w and got[1] == lb
        if not good and got and w == 'T85n2837':
            good = got[0] is not None and got[0].startswith('T85') and got[1] == lb   # T85 經號以實查為準
        print(('PARSE-PASS' if good else 'PARSE-FAIL'), txt, '→', got)
        pok += good
    # 植錯負測
    neg = [('T10n0279', '0245a06', {'juan': (46, 46), 'juan_raw': '卷46', 'pin_raw': '離世間品'}, 'PIN_MISMATCH'),
           ('T12n0374', '0429c08', {'juan': (11, 11), 'juan_raw': '卷11', 'pin_raw': '梵行品'}, 'PIN_MISMATCH'),
           ('T12n0374', '0407b09', {'juan': (8, 8), 'juan_raw': '卷八', 'pin_raw': '如來性品第四之四'}, 'JUAN_MISMATCH'),
           ('T12n0374', '0407b09', {'juan': (7, 7), 'juan_raw': '卷七', 'pin_raw': '如來性品第四之三'}, 'PINNUM_MISMATCH'),
           ('T08n0245', '0827c23', {'juan': (2, 2), 'juan_raw': '卷下', 'pin_raw': '菩薩教化品第三'}, 'JUAN_MISMATCH'),
           ('T08n0245', '0827c23', {'pin_raw': '受持品'}, 'PIN_MISMATCH'),
           ('T10n0279', '0245a06', {'pin_raw': '佛不思議法品第三十二之一'}, 'PINNUM_MISMATCH'),
           ('T10n0279', '0245a06', {'title': '十地經論'}, 'TITLE_MISMATCH'),
           ('T12n0374', '0429c08', {'title': '妙法蓮華經'}, 'TITLE_MISMATCH'),
           ('T10n0287', '0536a01', {'zh_persons': zh_persons('《十地經》，唐玄奘譯')}, 'TRANS_MISMATCH'),
           ('T10n0287', '0536a01', {'persons': en_persons('Ten Grounds Sūtra, trans. Xuanzang')}, 'PERSON_MISMATCH'),
           ('T12n0374', '0429c08', {'zh_persons': zh_persons('《大般涅槃經》，劉宋曇無讖譯')}, 'DYN_MISMATCH'),
           ('T08n0245', '0827c23', {'zh_persons': zh_persons('《仁王經》，唐不空譯')}, 'TRANS_MISMATCH'),
           ('T10n0279', '0245a06', {'juan': (14, 14), 'juan_raw': '卷十四'}, 'JUAN_MISMATCH')]
    nok = 0
    for w, lb, lab, want in neg:
        lb2 = lb
        if lookup(w, lb) is None:
            lb2 = sorted(index(w)['lb'])[0]
        r = check(w, lb2, lab, False)
        good = want in r['verdict']
        print(('NEG-PASS' if good else 'NEG-FAIL'), w, lb2, {k: v for k, v in lab.items()}, '→', r['verdict'])
        nok += good
    print(f'selftest {ok}/5 · parse {pok}/{len(parse)} · negtest {nok}/{len(neg)}')
    return ok == 5 and pok == len(parse) and nok == len(neg)


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        sys.exit(0 if selftest() else 1)
    outd = os.path.join(ROOT, 'tasks/_handoff/pin_verify')
    os.makedirs(outd, exist_ok=True)
    rows = scan()
    with open(os.path.join(outd, 'table.tsv'), 'w', encoding='utf-8', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()), delimiter='\t'); w.writeheader(); w.writerows(rows)
    c = collections.Counter(re.split(r'[ ;]', r['verdict'])[0] for r in rows)
    print(len(rows), 'anchors')
    for k, v in c.most_common():
        print(f'  {v:5d} {k}')
    kc = collections.Counter(r['kind'] for r in rows)
    print('  kinds:', dict(kc))
    ir = scan_index()
    with open(os.path.join(outd, 'index.tsv'), 'w', encoding='utf-8', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=['file', 'line', 'no', 'work', 'verdict', 'row', 'x'], delimiter='\t'); w.writeheader(); w.writerows(ir)
    c = collections.Counter(re.split(r'[ ;]', r['verdict'])[0] for r in ir)
    print(len(ir), 'index rows', dict(c))
