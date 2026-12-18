#!/usr/bin/env python3
"""verify_quotes_verbatim — 常設引文閘（WO_20261218_BATCH 丙）。

規：六冊 papers、book（中英檔皆掃）凡引號（「」『』）或 blockquote 內、旁帶藏經出處之中文引文，
須於所標之經逐字命中：
  · 容「……」與括注分段（每段各須命中），容異體歸併（quote_core.SEED_GROUPS），容底本夾註、甲本異文；
  · 出處帶頁欄錨者，須命中於錨之前後一欄內；只帶卷者，須在該卷；無錨無卷者，全經內命中即可。
不中者（含所標經不能於底本定經者）列出。漢字少於 MINQ 之短串、純英引文、旁無藏經出處者不在閘內。

白名單 scripts/verify_quotes_verbatim.whitelist.tsv：既有不中者，逐條附判語。白名單只減不增：
  · 條數不得多於 WL_MAX（本檔常數，只許調小）；
  · 白名單內之條今已命中或已不存在者，報「應刪」（亦紅），刪後隨手調小 WL_MAX。
負測：--negtest 於暫存複本植三種錯（改一字、換他經之句、錨移他處），三者皆須紅。

跑法：python3 scripts/verify_quotes_verbatim.py            （全倉；綠＝exit 0）
      python3 scripts/verify_quotes_verbatim.py --negtest  （負測；三種錯皆紅＝exit 0）
      python3 scripts/verify_quotes_verbatim.py --dump-fails F.tsv （列今不中者，供立白名單）
依賴：scripts/quote_core.py、scripts/pin_verify.py、scripts/pin_verify_xml.py；底本 CBETA XML P5（環境變數 CBETA_XML_ROOT，未設則取本倉同層 tripitaka/xml-p5-master）。
"""
import os, sys, re, csv, hashlib, shutil, tempfile, argparse, collections

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import quote_core as Q                                   # noqa: E402

WL = os.path.join(HERE, 'verify_quotes_verbatim.whitelist.tsv')
WL_MAX = 1293     # 2026-12-18 立表 1403；同日批二刪 127、判誤收新入 17，調小至 1293；此後只許調小


def qkey(rel, raw):
    return rel + '#' + hashlib.sha1(Q.fold(Q.cjk_only(raw)).encode()).hexdigest()[:12]


def in_scope(q):
    return (not getattr(q, 'pure_en', False)) and q.srcs and q.segs and q.total >= Q.MINQ


def _classify_group(qs):
    out = []
    for q in qs:
        r = Q.classify_local(q)
        if r and r['cls'] == '甲':
            continue
        if r is None:
            why = '所標經內不中'
        elif r['cls'] == '乙':
            why = '錨或卷外：經內見於 ' + r['lb']
        else:
            why = '所標經不能於底本定經'
        out.append(dict(key=qkey(q.rel, q.raw), rel=q.rel, line=q.line, raw=q.raw[:80],
                        src='; '.join(s.label() for s in q.srcs), why=why))
    return out


def check_tree(root, procs=8):
    """回 (checked, fails)。fails: list of dict(key, rel, line, raw, src, why)。依所標首經分組並行。"""
    qs = []
    for v, rel, area in Q.target_files(root):
        qs += [q for q in Q.scan_file(v, rel, area, root) if in_scope(q)]
    groups = collections.defaultdict(list)
    for q in qs:
        groups[([w for s in q.srcs for w in s.works] or [''])[0]].append(q)
    from multiprocessing import Pool
    with Pool(procs) as pool:
        parts = pool.map(_classify_group, sorted(groups.values(), key=len, reverse=True), chunksize=1)
    fails = sorted((f for p in parts for f in p), key=lambda f: (f['rel'], f['line'], f['raw']))
    return len(qs), fails


def read_wl():
    if not os.path.exists(WL):
        return {}
    out = {}
    with open(WL, encoding='utf-8') as fh:
        for row in csv.DictReader(fh, delimiter='\t', quoting=csv.QUOTE_NONE):
            out[row['key']] = row
    return out


def gate(root=ROOT, quiet=False):
    checked, fails = check_tree(root)
    wl = read_wl()
    fk = collections.Counter(f['key'] for f in fails)
    new = [f for f in fails if f['key'] not in wl]
    stale = [k for k in wl if k not in fk]
    over = len(wl) > WL_MAX
    red = bool(new or stale or over)
    if not quiet:
        print(f'verify_quotes_verbatim: 檢 {checked} 引，不中 {len(fails)}，白名單 {len(wl)}/{WL_MAX}')
        for f in new:
            print(f"  ✗ 新不中 {f['rel']}:{f['line']}「{f['raw']}」 標 {f['src']} — {f['why']}")
        for k in stale:
            print(f"  ✗ 白名單應刪（今已中或已不存）{k}  {wl[k].get('檔行', '')}")
        if over:
            print(f'  ✗ 白名單 {len(wl)} 條逾上限 {WL_MAX}（只減不增）')
        print('RED' if red else 'GREEN')
    return red, new, stale


# ------------------------------------------------------------------ 負測
def _pick(root):
    """揀一條今命中、帶頁欄錨、所在行只此一引之中文行內引文。"""
    for v, rel, area in Q.target_files(root):
        if Q.is_en(rel) or '/papers/' not in rel:
            continue
        qs = [q for q in Q.scan_file(v, rel, area, root) if in_scope(q)]
        per_line = collections.Counter(q.line for q in qs)
        for q in qs:
            if per_line[q.line] != 1 or q.typ != '行內「」' or len(q.segs) != 1 or q.total < 8:
                continue
            s = [s for s in q.srcs if s.works and s.ord is not None]
            if len(q.srcs) != 1 or not s:
                continue
            r = Q.classify_local(q)
            if r and r['cls'] == '甲':
                return q, s[0], r
    raise SystemExit('negtest: 揀不到可植錯之引文')


def _plant(root, rel, line, old, new):
    p = os.path.join(root, rel)
    L = open(p, encoding='utf-8').read().split('\n')
    assert old in L[line - 1], (rel, line, old)
    L[line - 1] = L[line - 1].replace(old, new, 1)
    open(p, 'w', encoding='utf-8').write('\n'.join(L))


def negtest():
    tmp = tempfile.mkdtemp(prefix='vqv_neg_')
    try:
        base = os.path.join(tmp, 'base')
        os.makedirs(base)
        for v in Q.VOLS:
            shutil.copytree(os.path.join(ROOT, v), os.path.join(base, v))
        q, src, r = _pick(base)
        line = open(os.path.join(base, q.rel), encoding='utf-8').read().split('\n')[q.line - 1]
        seg = q.segs[0]
        print(f'negtest 揀：{q.rel}:{q.line}「{q.raw[:40]}」 標 {src.label()} 實見 {r["lb"]}')
        # 一、改一字：引文中段一字換為不在該經此處之字
        mid = len(q.raw) // 2
        while not re.match('[' + Q.CJK + ']', q.raw[mid]):
            mid += 1
        ch = '鼎' if q.raw[mid] != '鼎' else '鑊'
        cases = [('改一字', q.raw, q.raw[:mid] + ch + q.raw[mid + 1:], q.line)]
        # 二、換他經之句：取他經（非所標經）一段同長之文
        other = 'T08n0235' if src.works[0] != 'T08n0235' else 'T09n0262'
        ob = Q.load(other).vs[0].buf
        cases.append(('換他經之句', q.raw, ob[5000:5000 + max(len(seg), 8)], q.line))
        # 三、錨移他處：所標頁加十頁（同經他處）；錨或在本行，或在本行腳註定義
        L = open(os.path.join(base, q.rel), encoding='utf-8').read().split('\n')
        marks = Q.MARK.findall(line)
        cand = [q.line] + [i + 1 for i, l in enumerate(L)
                           if Q.FNDEF.match(l) and Q.FNDEF.match(l).group(1) in marks]
        aline = next((i for i in cand if src.page in L[i - 1]), None)
        if not aline:
            raise SystemExit('negtest: 揀中引文之錨不在本行或其腳註')
        pg = re.fullmatch(r'(\d{3,4})([abc]\d{0,2})', src.page)
        newpg = str(int(pg.group(1)) + 10).zfill(len(pg.group(1))) + pg.group(2)
        cases.append(('錨移他處', src.page, newpg, aline))
        allred = True
        for name, old, new, at in cases:
            d = os.path.join(tmp, name)
            shutil.copytree(base, d)
            _plant(d, q.rel, at, old, new)
            _, fails = check_tree(d)
            hit = [f for f in fails if f['rel'] == q.rel and f['line'] == q.line]
            ok = bool(hit)
            allred &= ok
            print(f"  {'紅 ✓' if ok else '綠 ✗（閘漏）'} {name}：{old[:20]} → {new[:20]}"
                  + (f"　{hit[0]['why']}" if hit else ''))
            shutil.rmtree(d)
        print('NEGTEST PASS（三錯皆紅）' if allred else 'NEGTEST FAIL')
        return 0 if allred else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--negtest', action='store_true')
    ap.add_argument('--dump-fails')
    a = ap.parse_args()
    if a.negtest:
        sys.exit(negtest())
    if a.dump_fails:
        n, fails = check_tree(ROOT)
        with open(a.dump_fails, 'w', encoding='utf-8') as fh:
            fh.write('key\t檔行\t引\t所標\t不中因\n')
            for f in fails:
                fh.write(f"{f['key']}\t{f['rel']}:{f['line']}\t{f['raw']}\t{f['src']}\t{f['why']}\n")
        print(n, len(fails))
        return
    red, _, _ = gate()
    sys.exit(1 if red else 0)


if __name__ == '__main__':
    main()
