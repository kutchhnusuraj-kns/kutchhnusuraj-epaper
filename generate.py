#!/usr/bin/env python3
"""Kutchhnusuraj e-paper generator.

Reads the latest approved news from Firestore (public read), lays them out as a
newspaper with the KUTCHH NU SURAJ masthead, and writes:
  docs/editions/<date>/kutchhnusuraj-<date>.pdf
  docs/editions/<date>/page-N.jpg
  docs/latest.json, docs/editions.json
The Flutter app reads latest.json.
"""
import argparse, datetime, html, json, pathlib, re, shutil, subprocess, sys
import requests
from weasyprint import HTML

ROOT = pathlib.Path(__file__).resolve().parent
PROJECT = 'kutchhnusuraj-97c95'
BASE = f'https://firestore.googleapis.com/v1/projects/{PROJECT}/databases/(default)/documents'
SITE = 'https://kutchhnusuraj-kns.github.io/kutchhnusuraj-epaper'
MAX_STORIES = 30      # latest news used for one edition
MIN_STORIES = 5       # do not publish an edition with fewer news than this
VOLUME = 2            # "varsh"
FIRST_ISSUE = 16      # first auto edition number (last printed issue was 15)
KEEP_EDITIONS = 30
FONT_DIR = pathlib.Path(__import__('os').environ.get('FONT_DIR', ROOT / 'fonts'))

GUJ_DIGITS = str.maketrans('0123456789', '\u0AE6\u0AE7\u0AE8\u0AE9\u0AEA\u0AEB\u0AEC\u0AED\u0AEE\u0AEF')
WEEKDAYS = ['\u0AB8\u0ACB\u0AAE\u0AB5\u0ABE\u0AB0', '\u0AAE\u0A82\u0A97\u0AB3\u0AB5\u0ABE\u0AB0',
            '\u0AAC\u0AC1\u0AA7\u0AB5\u0ABE\u0AB0', '\u0A97\u0AC1\u0AB0\u0AC1\u0AB5\u0ABE\u0AB0',
            '\u0AB6\u0AC1\u0A95\u0ACD\u0AB0\u0AB5\u0ABE\u0AB0', '\u0AB6\u0AA8\u0ABF\u0AB5\u0ABE\u0AB0',
            '\u0AB0\u0AB5\u0ABF\u0AB5\u0ABE\u0AB0']
CAT_GUJ = {'INDIA': '\u0A87\u0AA8\u0ACD\u0AA1\u0ABF\u0AAF\u0ABE', 'GUJARAT': '\u0A97\u0AC1\u0A9C\u0AB0\u0ABE\u0AA4',
           'KUTCH': '\u0A95\u0A9A\u0ACD\u0A9B', 'CRIME': '\u0A95\u0ACD\u0AB0\u0ABE\u0A87\u0AAE',
           'POLITICS': '\u0AAA\u0ACB\u0AB2\u0ABF\u0A9F\u0ABF\u0A95\u0ACD\u0AB8'}
BANNERS = ['#c8102e', '#0b3d91', '#14110f', '#7a1f1f', '#0f5132']


def gnum(s):
    return str(s).translate(GUJ_DIGITS)


def parse_fields(doc):
    out = {'id': doc['name'].split('/')[-1]}
    for k, v in (doc.get('fields') or {}).items():
        out[k] = str(next(iter(v.values())))
    return out


def fetch(col):
    items, token = [], None
    while True:
        url = f'{BASE}/{col}?pageSize=300' + (f'&pageToken={token}' if token else '')
        r = requests.get(url, timeout=30)
        r.raise_for_status()
        j = r.json()
        items += [parse_fields(d) for d in j.get('documents', [])]
        token = j.get('nextPageToken')
        if not token:
            return items


def clean_paragraphs(text, limit):
    paras = [p.strip() for p in re.split(r'\n+', text or '') if p.strip() and not re.fullmatch(r'\[img\d+\]', p.strip())]
    out, used = [], 0
    for p in paras:
        if used + len(p) > limit:
            room = limit - used
            if room > 80:
                cut = p[:room]
                m = max(cut.rfind('.'), cut.rfind('\u0964'), cut.rfind(' '))
                out.append(cut[:m if m > 40 else room].rstrip(' ,;') + '\u2026')
            elif out:
                out[-1] = out[-1].rstrip('.\u0964') + '\u2026'
            break
        out.append(p)
        used += len(p)
    return out


def esc(s):
    return html.escape(s or '', quote=True)


def story_html(p, idx, cats, mode='v', limit=900):
    cat = CAT_GUJ.get((cats.get(p.get('categoryId'), '') or '').upper(), cats.get(p.get('categoryId'), ''))
    imgs = [u.strip() for u in (p.get('images') or p.get('imageUrl') or '').split('\n') if u.strip()][:2]
    paras = clean_paragraphs(p.get('description'), limit)
    color = BANNERS[idx % len(BANNERS)]
    ptxt = []
    for i, para in enumerate(paras):
        first = ' class="first"' if i == 0 else ''
        label = f'<b class="dl">{esc(cat)}</b> ' if i == 0 and cat else ''
        ptxt.append(f'<p{first}>{label}{esc(para)}</p>')
    by = ''
    if p.get('byName'):
        by = f'<div class="by">\u0AA8\u0ABE\u0A97\u0AB0\u0ABF\u0A95 \u0AB0\u0ABF\u0AAA\u0ACB\u0AB0\u0ACD\u0A9F\u0AB0: {esc(p["byName"])}</div>'
    head = f'<div class="kicker">{esc(cat)}</div><h2 style="background:{color}">{esc(p.get("title"))}</h2>'
    if mode == 'h':
        pic = ''.join(f'<img class="photo" src="{esc(u)}">' for u in imgs[:1])
        body = f'<div class="hbody">' + (f'<div class="pic">{pic}</div>' if pic else '') + f'<div class="txt">{"".join(ptxt)}{by}</div></div>'
        return f'<article class="box story hs">{head}{body}</article>'
    out = [f'<article class="box story">{head}']
    if imgs:
        out.append(f'<img class="photo" src="{esc(imgs[0])}">')
    for i, t in enumerate(ptxt):
        out.append(t)
        if i == 0 and len(imgs) > 1:
            out.append(f'<img class="photo small" src="{esc(imgs[1])}">')
    out.append(by)
    out.append('</article>')
    return ''.join(out)


def sections_html(rest, cats):
    """Vertical stories flow in 4 newspaper columns; horizontal stories span the full width."""
    out, i, idx, k = ['<div class="cols">'], 0, 1, 0
    while i < len(rest):
        nv = 5 if k % 2 == 0 else 4
        for p in rest[i:i + nv]:
            out.append(story_html(p, idx, cats, 'v', 560))
            idx += 1
        i += nv
        if i >= len(rest):
            break
        if k % 2 == 0:
            chunk = rest[i:i + 2]
            i += len(chunk)
            items = ''.join(story_html(p, idx + j, cats, 'h', 700) for j, p in enumerate(chunk))
            out.append(f'<div class="span"><div class="row">{items}</div></div>')
            idx += len(chunk)
        else:
            chunk = rest[i:i + 1]
            i += 1
            out.append(f'<div class="span"><div class="row wide">{story_html(chunk[0], idx, cats, "h", 1200)}</div></div>')
            idx += 1
        k += 1
    out.append('</div>')
    return ''.join(out)


def mast_svg():
    import math
    cx, cy, R = 700, 132, 420
    rays = []
    for a in range(-84, 85, 7):
        a1, a2 = math.radians(a - 1.7), math.radians(a + 1.7)
        pts = f'{cx},{cy} {cx + R*math.sin(a1):.1f},{cy - R*math.cos(a1):.1f} {cx + R*math.sin(a2):.1f},{cy - R*math.cos(a2):.1f}'
        rays.append(f'<polygon points="{pts}" fill="#e8421a" fill-opacity="0.42"/>')
    return (
        '<svg class="sky" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 184" preserveAspectRatio="none">'
        '<defs><linearGradient id="sk" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#b8a6e6"/>'
        '<stop offset="0.6" stop-color="#f6c8a6"/><stop offset="1" stop-color="#f3a25c"/></linearGradient>'
        '<linearGradient id="se" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ebb9a8"/>'
        '<stop offset="1" stop-color="#a99bd9"/></linearGradient></defs>'
        '<rect width="1000" height="184" fill="url(#sk)"/>' + ''.join(rays) +
        f'<circle cx="{cx}" cy="{cy}" r="50" fill="#e23a16"/>'
        f'<rect x="0" y="{cy}" width="1000" height="{184 - cy}" fill="#c6b6ea"/>'
        f'<rect x="0" y="{cy + 14}" width="1000" height="{184 - cy - 14}" fill="#b2a2dd"/>'
        '</svg>'
    )


def build_html(posts, cats, d, issue, npages=3):
    date_s = gnum(d.strftime('%d-%m-%Y'))
    wd = WEEKDAYS[d.weekday()]
    lead_i = next((i for i, p in enumerate(posts) if (p.get('images') or p.get('imageUrl'))), 0)
    lead = posts[lead_i]
    rest = [p for i, p in enumerate(posts) if i != lead_i]
    lead_imgs = [u.strip() for u in (lead.get('images') or lead.get('imageUrl') or '').split('\n') if u.strip()]
    cat0 = CAT_GUJ.get((cats.get(lead.get('categoryId'), '') or '').upper(), '')
    lead_block = (
        f'<section class="lead"><h1>{esc(lead.get("title"))}</h1>'
        + (f'<img class="leadimg" src="{esc(lead_imgs[0])}">' if lead_imgs else '')
        + '</section>'
    )
    lead_paras = clean_paragraphs(lead.get('description'), 1700)
    lead_cat = CAT_GUJ.get((cats.get(lead.get('categoryId'), '') or '').upper(), '')
    lead_txt = ''.join(
        f'<p>{("<b class=dl>" + esc(lead_cat) + "</b> ") if i == 0 and lead_cat else ""}{esc(t)}</p>'
        for i, t in enumerate(lead_paras))
    stories = f'<div class="box leadtext">{lead_txt}</div>' + sections_html(rest, cats)
    font = FONT_DIR.as_uri()
    css = f'''
@font-face {{ font-family: Hind; src: url({font}/HindVadodara-Regular.ttf); font-weight: 400; }}
@font-face {{ font-family: Hind; src: url({font}/HindVadodara-SemiBold.ttf); font-weight: 600; }}
@font-face {{ font-family: Hind; src: url({font}/HindVadodara-Bold.ttf); font-weight: 700; }}
@font-face {{ font-family: NotoGu; src: url({font}/NotoSansGujarati.ttf); font-weight: 100 900; }}
@page {{ size: 350mm 550mm; margin: 40mm 12mm 16mm 12mm;
  background: linear-gradient(#fff 0, #fff 7mm, #efdfc6 7mm, #efdfc6 33mm, #fff 33mm);
  background-size: 350mm 550mm; background-position: -12mm -40mm; background-repeat: no-repeat;
  @top-left {{ content: counter(page, gujarati); font: 700 26pt Hind, NotoGu, sans-serif; color: #fff; background: #14110f;
      width: 18mm; text-align: center; vertical-align: middle; margin: 11mm 0 11mm 0; padding: 0; }}
  @top-center {{ content: url(logo_small.jpg); vertical-align: middle; }}
  @top-right {{ content: "\u0AA4\u0ABE. {date_s}, {wd}"; font: 700 15pt Hind, NotoGu, sans-serif; color: #14110f;
      background: #fff; padding: 2mm 5mm; margin: 11mm 0 11mm 0; vertical-align: middle; }}
  @bottom-center {{ content: "Editor, Printer, Publisher & Owned By Haresh Dhaiyda, Published at BHATTPALIYA VISTAR, BHACHAU-KUTCH, GUJARAT 370140 DIST - KUTCH, GUJARAT";
      font: 600 7.5pt Hind, NotoGu, sans-serif; color: #222; }}
}}
@page :first {{ margin-top: 8mm; background: #fff;
  @top-left {{ content: none; background: none; }} @top-center {{ content: none; }} @top-right {{ content: none; background: none; }} }}
body {{ font-family: Hind, NotoGu, sans-serif; color: #111; font-size: 11pt; line-height: 1.38; margin: 0; }}
.mast {{ position: relative; height: 60mm; overflow: hidden; border: 0.6pt solid #b9a7d9; }}
.sky {{ position: absolute; left: 0; top: 0; width: 100%; height: 100%; }}
.lg {{ position: absolute; left: 5mm; top: 7mm; width: 46mm; height: 46mm; border-radius: 50%; background: #fff; border: 1.4mm solid #c8941a; overflow: hidden; }}
.lg img {{ width: 31mm; height: 31mm; margin: 6.2mm; }}
.rni {{ position: absolute; left: 62mm; top: 3.5mm; background: #fff; padding: 0.6mm 3mm; font-size: 10pt; font-weight: 600; font-family: Arial, Helvetica, sans-serif; }}
.tg {{ position: absolute; left: 62mm; top: 12mm; font-size: 17pt; font-weight: 700; color: #14110f; }}
.tt {{ position: absolute; left: 62mm; top: 17mm; font-size: 78pt; line-height: 1.15; font-weight: 700; color: #14110f; white-space: nowrap; }}
.tt .s {{ color: #d4141f; }}
.sub {{ position: absolute; left: 63mm; top: 48mm; font-size: 15pt; font-weight: 700; letter-spacing: 1.6pt; color: #14110f; font-family: Arial, Helvetica, sans-serif; }}
.ed {{ position: absolute; right: 5mm; top: 6mm; width: 52mm; height: 48mm; background: #fff; border-radius: 4mm; border: 0.8mm solid #14110f; text-align: center; }}
.ed .e {{ margin-top: 3mm; font-size: 26pt; font-weight: 700; color: #d4141f; line-height: 1.2; }}
.ed .n {{ font-size: 22pt; font-weight: 700; color: #14110f; line-height: 1.3; }}
.ed .d {{ font-size: 15pt; font-weight: 700; color: #333; line-height: 1.3; }}
.ed .w {{ font-size: 13pt; font-weight: 600; color: #555; }}
.bar1, .bar2 {{ background: #d6f0fa; font-weight: 700; padding: 1.6mm 3mm; font-size: 12.5pt; }}
.bar2 {{ background: #e6f6fc; font-family: Arial, Helvetica, sans-serif; font-weight: 700; font-size: 11pt; margin-bottom: 4mm;
  display: flex; justify-content: space-between; }}
.lead {{ margin-bottom: 4mm; }}
.lead h1 {{ background: #c8102e; color: #fff; font-size: 40pt; line-height: 1.12; font-weight: 700; margin: 0; padding: 4mm 6mm; text-align: center; }}
.leadimg {{ width: 100%; height: auto; max-height: 135mm; object-fit: contain; display: block; margin-top: 3mm; background: #fff; }}
.allstories {{ margin-top: 1mm; }}
.cols {{ column-count: 4; column-gap: 5mm; column-rule: 0.4pt solid #999; }}
.cols .story {{ break-inside: avoid; margin-bottom: 4mm; display: block; }}
.span {{ column-span: all; margin: 1mm 0 4mm; }}
.row {{ display: flex; gap: 4mm; align-items: flex-start; }}
.box {{ border: 0.8pt solid #6f6f6f; padding: 2.5mm; flex: 1 1 0; min-width: 0; background: #fff; }}
.leadtext {{ column-count: 3; column-gap: 5mm; column-rule: 0.4pt solid #999; margin-bottom: 4mm; }}
.hbody {{ display: flex; gap: 3mm; align-items: flex-start; }}
.hbody .pic {{ flex: 0 0 42%; min-width: 0; }}
.hbody .txt {{ flex: 1 1 0; min-width: 0; }}
.wide .hbody .pic {{ flex: 0 0 36%; }}
.wide .hbody .txt {{ column-count: 2; column-gap: 5mm; column-rule: 0.4pt solid #bbb; }}
.hbody .photo {{ max-height: 100mm; margin: 0; }}
.story {{ margin-bottom: 0; }}
.kicker {{ break-after: avoid; font-size: 8.5pt; font-weight: 700; color: #c8102e; letter-spacing: .3pt; margin-bottom: 1mm; }}
h2 {{ color: #fff; font-size: 17pt; line-height: 1.2; font-weight: 700; margin: 0 0 2mm; padding: 2mm 2.5mm; break-after: avoid; }}
.photo {{ width: 100%; height: auto; max-height: 68mm; object-fit: contain; display: block; margin: 0 0 2mm; background: #fff; }}
.photo.small {{ max-height: 55mm; margin: 2mm 0; }}
p {{ margin: 0 0 1.6mm; text-align: justify; orphans: 3; widows: 3; font-size: 10.6pt; }}
.dl {{ font-weight: 700; }}
.by {{ font-size: 8.5pt; color: #444; margin-top: 1mm; font-style: italic; }}
'''
    body = f'''
<div class="mast">{mast_svg()}
<div class="lg"><img src="logo.png"></div>
<div class="rni">RNI: GUJGUJ2023/88770</div>
<div class="tg">\u0A95\u0A9A\u0ACD\u0A9B\u0AA8\u0ABE \u0AB8\u0AAE\u0ABE\u0A9A\u0ABE\u0AB0\u0ACB\u0AA8\u0ACB \u0A89\u0A97\u0AA4\u0ACB \u0AA8\u0AB5\u0ACB \u0AB8\u0AC2\u0AB0\u0A9C</div>
<div class="tt">\u0A95\u0A9A\u0ACD\u0A9B\u0AA8\u0AC1\u0A82 <span class="s">\u0AB8\u0AC2\u0AB0\u0A9C</span></div>
<div class="sub">KUTCH NU SURAJ</div>
<div class="ed"><div class="e">\u0A88-\u0AAA\u0AC7\u0AAA\u0AB0</div><div class="n">\u0A85\u0A82\u0A95 {gnum(issue)}</div><div class="d">{date_s}</div><div class="w">{wd}</div></div>
</div>
<div class="bar1">\u0AA4\u0A82\u0AA4\u0ACD\u0AB0\u0AC0 : \u0AB9\u0AB0\u0AC7\u0AB6 \u0AA7\u0AC8\u0AAF\u0AA1\u0ABE : \u0AB8\u0AB9\u0AA4\u0A82\u0AA4\u0ACD\u0AB0\u0AC0 \u0A9C\u0AAF\u0AC7\u0AB6 \u0AA7\u0AC8\u0AAF\u0AA1\u0ABE &nbsp; \u0AB5\u0AB0\u0ACD\u0AB7 {gnum(f"{VOLUME:02d}")} &nbsp; \u0A85\u0A82\u0A95 {gnum(issue)} &nbsp; \u0A95\u0A9A\u0ACD\u0A9B &nbsp; \u0AA4\u0ABE. {date_s}, {wd} &nbsp; \u0AAA\u0ABE\u0AA8\u0ABE {gnum(f"{npages:02d}")}</div>
<div class="bar2"><span>Editor : Haresh Dhaiyda, Volume {VOLUME} Issue {issue} KUTCH &nbsp; Date : {d.strftime("%d-%m-%Y")} &nbsp; Pages : {npages}</span><span style="font-family:Hind,NotoGu,sans-serif">\u0A95\u0A9A\u0ACD\u0A9B, \u0A97\u0AC1\u0A9C\u0AB0\u0ABE\u0AA4 \u0A85\u0AA8\u0AC7 \u0AA6\u0AC7\u0AB6\u0AA8\u0AC0 \u0A96\u0AAC\u0AB0</span></div>
{lead_block}
<div class="allstories">{stories}</div>
'''
    return f'<!doctype html><html><head><meta charset="utf-8"><style>{css}</style></head><body>{body}</body></html>'


def deleted_dates():
    try:
        r = requests.get(f'{BASE}/config/epaper', timeout=20)
        if r.status_code != 200:
            return set()
        v = r.json().get('fields', {}).get('deleted', {}).get('stringValue', '')
        return {x.strip() for x in v.split(',') if x.strip()}
    except Exception:
        return set()


def write_state(out, state):
    (out / 'editions.json').write_text(json.dumps(state, ensure_ascii=False, indent=1), 'utf-8')
    latest = out / 'latest.json'
    if state['editions']:
        latest.write_text(json.dumps(state['editions'][0], ensure_ascii=False, indent=1), 'utf-8')
    elif latest.exists():
        latest.unlink()


def load_state(out):
    f = out / 'editions.json'
    return json.loads(f.read_text('utf-8')) if f.exists() else {'editions': []}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(ROOT / 'docs'))
    ap.add_argument('--sample', help='local json {"posts":[...],"cats":{id:name}} instead of Firestore')
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--date', help='YYYY-MM-DD (default: today in IST)')
    a = ap.parse_args()
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / '.nojekyll').touch()

    if a.sample:
        j = json.loads(pathlib.Path(a.sample).read_text('utf-8'))
        posts, cats = j['posts'], j['cats']
    else:
        cats = {c['id']: c.get('name', '') for c in fetch('categories')}
        posts = fetch('posts')
    posts = [p for p in posts if p.get('status', 'approved') == 'approved' and p.get('title') and p.get('description')]
    posts.sort(key=lambda p: p.get('createdAt', ''), reverse=True)
    posts = posts[:MAX_STORIES]
    if len(posts) < MIN_STORIES:
        print(f'only {len(posts)} news - need {MIN_STORIES}. skipping')
        return 0

    state = load_state(out)
    dele = set() if a.sample else deleted_dates()
    gone = [e for e in state['editions'] if e['date'] in dele]
    if gone:
        for e in gone:
            shutil.rmtree(out / 'editions' / e['date'], ignore_errors=True)
        state['editions'] = [e for e in state['editions'] if e['date'] not in dele]
        write_state(out, state)
        print('removed deleted editions:', [e['date'] for e in gone])
    newest = posts[0].get('id', '') + '|' + posts[0].get('createdAt', '')
    if state['editions'] and not a.force and state['editions'][0].get('newest') == newest:
        print('no new news since last edition. skipping')
        return 0

    ist = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
    d = datetime.date.fromisoformat(a.date) if a.date else datetime.datetime.now(ist).date()
    ds = d.isoformat()
    if ds in dele and not a.force:
        print('today edition was deleted from admin panel. skipping (use force to rebuild)')
        return 0
    existing = next((e for e in state['editions'] if e['date'] == ds), None)
    issue = existing['issue'] if existing else (max([e['issue'] for e in state['editions']], default=FIRST_ISSUE - 1) + 1)

    folder = out / 'editions' / ds
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    pdf = folder / f'kutchhnusuraj-{ds}.pdf'
    base = str(ROOT) + '/'
    npages = len(HTML(string=build_html(posts, cats, d, issue), base_url=base).render().pages)
    HTML(string=build_html(posts, cats, d, issue, npages), base_url=base).write_pdf(str(pdf))
    subprocess.run(['pdftoppm', '-r', '110', '-jpeg', '-jpegopt', 'quality=82', str(pdf), str(folder / 'page')], check=True)
    pages = sorted(p.name for p in folder.glob('page-*.jpg'))
    pages = sorted(pages, key=lambda n: int(re.search(r'(\d+)', n).group(1)))
    # pdftoppm pads numbers (page-01.jpg) for 10+ pages; normalise to page-N.jpg
    norm = []
    for n in pages:
        k = int(re.search(r'(\d+)', n).group(1))
        new = f'page-{k}.jpg'
        if n != new:
            (folder / n).rename(folder / new)
        norm.append(new)
    entry = {
        'date': ds, 'issue': issue, 'volume': VOLUME, 'count': len(posts), 'newest': newest,
        'title': f'\u0A85\u0A82\u0A95 {gnum(issue)} \u2022 {gnum(d.strftime("%d-%m-%Y"))}',
        'pdf': f'{SITE}/editions/{ds}/{pdf.name}',
        'pages': [f'{SITE}/editions/{ds}/{n}' for n in norm],
    }
    state['editions'] = [entry] + [e for e in state['editions'] if e['date'] != ds]
    state['editions'].sort(key=lambda e: e['date'], reverse=True)
    for old in state['editions'][KEEP_EDITIONS:]:
        shutil.rmtree(out / 'editions' / old['date'], ignore_errors=True)
    state['editions'] = state['editions'][:KEEP_EDITIONS]
    write_state(out, state)
    print(f'edition {ds} issue {issue}: {len(posts)} news, {len(norm)} pages')
    return 0


if __name__ == '__main__':
    sys.exit(main())
