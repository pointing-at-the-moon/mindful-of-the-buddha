#!/usr/bin/env python3
"""pin_verify_xml — 只讀：CBETA P5 XML 錨 → 底本位置（經題、譯者、卷、品 mulu、品題行）。

WO_20261217_PIN_verify（six-practice-gates）。源自 attainment-signatures/scripts/pin_verify_xml.py，
本倉調整：T、X 二藏；X 檔另收 R 版（新文豐卍續藏）行號；經號、冊頁 → 檔之反查。不寫任何 XML。
lookup(work, lb) -> dict(title, author, juan, pin, stack, head, ...)
"""
import re, os, glob, functools

# 底本位置：環境變數 CBETA_XML_ROOT；未設則取本倉同層之 tripitaka/xml-p5-master
XML_ROOT = os.environ.get('CBETA_XML_ROOT') or os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'tripitaka', 'xml-p5-master'))
TOK = re.compile(
    r'<lb\b(?P<lbattr>[^>]*?)/>'
    r'|<milestone\b[^>]*?unit="juan"[^>]*?/>'
    r'|<cb:juan\b[^>]*?fun="open"[^>]*>'
    r'|<cb:mulu\b(?P<mattr>[^>]*)>(?P<mtext>.*?)</cb:mulu>'
    r'|<head\b[^>]*>(?P<head>.*?)</head>', re.S)
TAG = re.compile(r'<[^>]+>')
WORK = re.compile(r'([TX])(\d{2})n(\d{4}[A-Za-z]?)$')


def _path(work):
    m = WORK.match(work)
    if not m:
        raise ValueError(work)
    return os.path.join(XML_ROOT, m.group(1), m.group(1) + m.group(2), work + '.xml')


@functools.lru_cache(maxsize=None)
def catalog(canon):
    """經號（四位、無字尾）→ [work…]；冊 → [work…]。"""
    by_no, by_vol = {}, {}
    for p in sorted(glob.glob(os.path.join(XML_ROOT, canon, canon + '*', canon + '*.xml'))):
        w = os.path.basename(p)[:-4]
        m = WORK.match(w)
        if not m:
            continue
        no = re.match(r'\d{4}', m.group(3)).group(0)
        by_no.setdefault(no, []).append(w)
        by_vol.setdefault(m.group(2), []).append(w)
    return by_no, by_vol


@functools.lru_cache(maxsize=None)
def header(work):
    raw = open(_path(work), encoding='utf-8').read(20000)
    hdr = raw[:raw.find('<body')] if '<body' in raw else raw
    t = re.search(r'<title level="m"[^>]*>([^<]+)</title>', hdr)
    a = re.search(r'<author>([^<]*)</author>', hdr)
    return (t.group(1).strip() if t else ''), (a.group(1).strip() if a else '')


@functools.lru_cache(maxsize=None)
def index(work):
    canon = work[0]
    raw = open(_path(work), encoding='utf-8').read()
    title, author = header(work)
    body = raw[raw.find('<body'):raw.find('</body>')]
    out, rout = {}, {}
    juan = jopen = None
    stack, pin, head, cur = {}, None, None, None
    for m in TOK.finditer(body):
        s = m.group(0)
        if s.startswith('<lb'):
            attr = m.group('lbattr')
            n = re.search(r'\bn="([0-9]{4}[abc][0-9]{2})"', attr)
            ed = re.search(r'\bed="([^"]+)"', attr)
            if not n:
                continue
            ed = ed.group(1) if ed else canon
            if ed.startswith('R'):
                rout.setdefault(ed + ':' + n.group(1), juan)
                continue
            if ed != canon:
                continue
            if cur is not None:
                out[cur]['head_at_end'] = head
                out[cur]['stack_end'] = dict(stack)
            cur = n.group(1)
            if cur not in out:
                out[cur] = dict(juan=juan, jopen=jopen, pin=pin, stack=dict(stack), head=head)
            else:
                cur = None
        elif s.startswith('<cb:juan'):
            jm = re.search(r'\bn="(\d+)"', s)
            jopen = int(jm.group(1)) if jm else jopen
        elif s.startswith('<milestone'):
            jm = re.search(r'\bn="(\d+)"', s)
            juan = int(jm.group(1)) if jm else juan
        elif s.startswith('<cb:mulu'):
            attr = m.group('mattr')
            txt = TAG.sub('', m.group('mtext')).strip()
            if 'type="卷"' in attr:
                continue
            lv = re.search(r'level="(\d+)"', attr)
            lv = int(lv.group(1)) if lv else 1
            ty = re.search(r'type="([^"]+)"', attr)
            ty = ty.group(1) if ty else ''
            stack = {k: v for k, v in stack.items() if k < lv}
            stack[lv] = (ty, txt)
            pin = _pin(stack)
        else:
            h = TAG.sub('', re.sub(r'<note\b.*?</note>', '', m.group('head') or '', flags=re.S)).strip()
            if h:
                head = re.sub(r'\s+', ' ', h)
    if cur is not None:
        out[cur]['head_at_end'] = head
        out[cur]['stack_end'] = dict(stack)
    juans = sorted({v['juan'] for v in out.values() if v['juan']})
    return dict(title=title, author=author, lb=out, r=rout, juans=juans)


def _pin(stack):
    lvs = sorted(stack)
    for i in range(len(lvs) - 1, -1, -1):
        ty, txt = stack[lvs[i]]
        if ty == '品' and re.fullmatch(r'之?[一二三四五六七八九十0-9]+', txt) and i > 0:
            return (stack[lvs[i - 1]][1], txt)
        if ty == '品':
            sub = None
            if i + 1 < len(lvs):
                sty, stxt = stack[lvs[i + 1]]
                if re.fullmatch(r'之?[一二三四五六七八九十0-9]+', stxt):
                    sub = stxt
            return (txt, sub)
    return None


def norm_lb(page):
    """'916a15'→'0916a15'；'0263c'→'0263c'（欄，無行）。"""
    m = re.fullmatch(r'(\d{1,4})([abc])(\d{0,2})', page)
    if not m:
        return None
    ln = m.group(3)
    if len(ln) == 1:
        ln = '0' + ln
    return m.group(1).zfill(4) + m.group(2) + ln


def resolve_lb(work, lb):
    """lb 可只到欄；回實存之行號或 None。"""
    ix = index(work)['lb']
    if lb in ix:
        return lb
    if len(lb) == 5:
        c = sorted(k for k in ix if k.startswith(lb))
        return c[0] if c else None
    return None


def lookup(work, lb):
    lb2 = resolve_lb(work, lb)
    if lb2 is None:
        return None
    ix = index(work)
    d = dict(title=ix['title'], author=ix['author'], lb=lb2, juans=ix['juans'])
    d.update(ix['lb'][lb2])
    # 只到欄者：該欄諸行之卷、品俱收（欄中換卷、換品）
    span = [k for k in ix['lb'] if k.startswith(lb)] if len(lb) == 5 else [lb2]
    d['juan_set'] = sorted({ix['lb'][k]['juan'] for k in span if ix['lb'][k]['juan']})
    extra = []
    for k in span:
        v = ix['lb'][k]
        extra += [t for (_, t) in v['stack'].values()] + [t for (_, t) in v.get('stack_end', {}).values()] + [v.get('head') or '', v.get('head_at_end') or '']
    d['span_hay'] = extra
    return d


@functools.lru_cache(maxsize=None)
def _raw(work):
    return open(_path(work), encoding='utf-8').read()


def _has_lb(work, lb):
    return re.search(r'<lb\b[^>]*\bn="' + lb + r'[^"]*"[^>]*ed="' + work[0] + r'"', _raw(work)) is not None \
        or re.search(r'<lb\b[^>]*ed="' + work[0] + r'"[^>]*\bn="' + lb, _raw(work)) is not None


def find_work(canon, vol=None, no=None, lb=None, juan=None):
    """以經號、冊、頁反查檔。回 (work, 說明)；不能唯一定者回 (None, 說明)。"""
    by_no, by_vol = catalog(canon)
    cands = []
    if no:
        cands = list(by_no.get(no.zfill(4), []))
        if vol:
            cands = [w for w in cands if w[1:3] == vol.zfill(2)] or cands
    elif vol:
        cands = list(by_vol.get(vol.zfill(2), []))
    else:
        return None, 'no-vol-no'
    if not cands:
        return None, 'no-file'
    if lb:
        hit = [w for w in cands if _has_lb(w, lb)]
        if len(hit) == 1:
            return hit[0], ''
        if len(hit) > 1 and juan:
            hj = [w for w in hit if juan in index(w)['juans']]
            if len(hj) == 1:
                return hj[0], 'by-juan'
        if len(hit) > 1:
            return None, 'ambig:' + ','.join(hit)
        if len(cands) == 1:
            return cands[0], 'lb-not-in-work'
        return None, 'lb-not-found'
    if len(cands) == 1:
        return cands[0], ''
    return None, 'ambig:' + ','.join(cands)


@functools.lru_cache(maxsize=None)
def author_blob():
    """全 T、X 之 <author>，供判「某某譯」之某某是否人名。"""
    out = []
    for canon in ('T', 'X'):
        for ws in catalog(canon)[0].values():
            for w in ws:
                out.append(header(w)[1])
    return '\n'.join(out)


@functools.lru_cache(maxsize=None)
def title_map():
    """經題 → [work]（T、X）。"""
    d = {}
    for canon in ('T', 'X'):
        for ws in catalog(canon)[0].values():
            for w in ws:
                d.setdefault(header(w)[0], []).append(w)
    return d


if __name__ == '__main__':
    import sys
    for arg in sys.argv[1:]:
        w, l = arg.split('_p')
        print(arg, lookup(w, l))
