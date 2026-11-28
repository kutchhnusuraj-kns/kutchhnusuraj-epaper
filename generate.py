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

GUJ_DIGITS = str.maketrans('0123456789', '\u0ae6\u0ae7\u0ae8\u0ae9\u0aea\u0aeb\u0aec\u0aed\u0aee\u0aef')
WEEKDAYS = ['\u0ab8\u0acb\u0aae\u0ab5\u0abe\u0ab0', '\u0aae\u0a82\u0a97\u0ab3\u0ab5\u0abe\u0ab0',
            '\u0aac\u0ac1\u0aa7\u0ab5\u0abe\u0ab0', '\u0a97\u0ac1\u0ab0\u0ac1\u0ab5\u0abe\u0ab0',
            '\u0ab6\u0ac1\u0a95\u0acd\u0ab0\u0ab5\u0abe\u0ab0', '\u0ab6\u0aa8\u0abf\u0ab5\u0abe\u0ab0',
            '\u0ab0\u0ab5\u0abf\u0ab5\u0abe\u0ab0']
CAT_GUJ = {'INDIA': '\u0a87\u0aa8\u0acd\u0aa1\u0abf\u0aaf\u0abe', 'GUJARAT': '\u0a97\u0ac1\u0a9c\u0ab0\u0abe\u0aa4',
           'KUTCH': '\u0a95\u0a9a\u0acd\u0a9b', 'CRIME': '\u0a95\u0acd\u0ab0\u0abe\u0a87\u0aae',
           'POLITICS': '\u0aaa\u0acb\u0ab2\u0abf\u0a9f\u0abf\u0a95\u0acd\u0ab8'}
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


def story_html(p, idx, cats, lead=False):
    cat = CAT_GUJ.get((cats.get(p.get('categoryId'), '') or '').upper(), cats.get(p.get('categoryId'), ''))
    imgs = [u.strip() for u in (p.get('images') or p.get('imageUrl') or '').split('\n') if u.strip()][:2]
    paras = clean_paragraphs(p.get('description'), 1700 if lead else 950)
    color = BANNERS[idx % len(BANNERS)]
    parts = [f'<article class="story">']
    if not lead:
        parts.append(f'<div class="kicker">{esc(cat)}</div>')
        parts.append(f'<h2 style="background:{color}">{esc(p.get("title"))}</h2>')
        if imgs:
            parts.append(f'<img class="photo" src="{esc(imgs[0])}">')
    for i, para in enumerate(paras):
        first = ' class="first"' if i == 0 else ''
        label = f'<b class="dl">{esc(cat)}</b> ' if i == 0 and cat else ''
        parts.append(f'<p{first}>{label}{esc(para)}</p>')
        if i == 0 and len(imgs) > 1 and not lead:
            parts.append(f'<img class="photo small" src="{esc(imgs[1])}">')
    if p.get('byName'):
        parts.append(f'<div class="by">\u0aa8\u0abe\u0a97\u0ab0\u0abf\u0a95 \u0ab0\u0abf\u0aaa\u0acb\u0ab0\u0acd\u0a9f\u0ab0: {esc(p["byName"])}</div>')
    parts.append('</article>')
    return ''.join(parts)


def build_html(posts, cats, d, issue):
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
    stories = story_html(lead, 0, cats, lead=True) + ''.join(story_html(p, i + 1, cats) for i, p in enumerate(rest))
    font = FONT_DIR.as_uri()
    css = f'''
@font-face {{ font-family: Hind; src: url({font}/HindVadodara-Regular.ttf); font-weight: 400; }}
@font-face {{ font-family: Hind; src: url({font}/HindVadodara-SemiBold.ttf); font-weight: 600; }}
@font-face {{ font-family: Hind; src: url({font}/HindVadodara-Bold.ttf); font-weight: 700; }}
@page {{ size: 350mm 550mm; margin: 40mm 12mm 16mm 12mm;
  background: linear-gradient(#fff 0, #fff 7mm, #efdfc6 7mm, #efdfc6 33mm, #fff 33mm);
  background-size: 350mm 550mm; background-position: -12mm -40mm; background-repeat: no-repeat;
  @top-left {{ content: counter(page, gujarati); font: 700 26pt Hind; color: #fff; background: #14110f;
      width: 18mm; text-align: center; vertical-align: middle; margin: 11mm 0 11mm 0; padding: 0; }}
  @top-center {{ content: url(logo_small.jpg); vertical-align: middle; }}
  @top-right {{ content: "\u0aa4\u0abe. {date_s}, {wd}"; font: 700 15pt Hind; color: #14110f;
      background: #fff; padding: 2mm 5mm; margin: 11mm 0 11mm 0; vertical-align: middle; }}
  @bottom-center {{ content: "Editor, Printer, Publisher & Owned By Haresh Dhaiyda, Published at BHATTPALIYA VISTAR, BHACHAU-KUTCH, GUJARAT 370140 DIST - KUTCH, GUJARAT";
      font: 600 7.5pt Hind; color: #222; }}
}}
@page :first {{ margin-top: 8mm; background: #fff;
  @top-left {{ content: none; background: none; }} @top-center {{ content: none; }} @top-right {{ content: none; background: none; }} }}
body {{ font-family: Hind, sans-serif; color: #111; font-size: 11pt; line-height: 1.38; margin: 0; }}
.mast {{ position: relative; }}
.mast img {{ width: 100%; display: block; }}
.mbox {{ position: absolute; left: 2%; top: 7%; width: 21.5%; height: 88%; display: flex; flex-direction: column; justify-content: center; align-items: center; text-align: center; }}
.mbox .e {{ font-size: 30pt; font-weight: 700; color: #c8102e; line-height: 1.1; }}
.mbox .n {{ font-size: 24pt; font-weight: 700; color: #14110f; }}
.mbox .d {{ font-size: 15pt; font-weight: 600; color: #333; }}
.bar1, .bar2 {{ background: #d6f0fa; font-weight: 700; padding: 1.6mm 3mm; font-size: 12.5pt; }}
.bar2 {{ background: #e6f6fc; font-family: Arial, Helvetica, sans-serif; font-weight: 700; font-size: 11pt; margin-bottom: 4mm;
  display: flex; justify-content: space-between; }}
.lead {{ margin-bottom: 4mm; }}
.lead h1 {{ background: #c8102e; color: #fff; font-size: 40pt; line-height: 1.12; font-weight: 700; margin: 0; padding: 4mm 6mm; text-align: center; }}
.leadimg {{ width: 100%; height: 118mm; object-fit: cover; display: block; margin-top: 3mm; }}
.cols {{ column-count: 4; column-gap: 6mm; column-rule: 0.4pt solid #999; }}
.story {{ margin-bottom: 4mm; }}
.kicker {{ break-after: avoid; font-size: 8.5pt; font-weight: 700; color: #c8102e; letter-spacing: .3pt; margin-bottom: 1mm; }}
h2 {{ color: #fff; font-size: 17pt; line-height: 1.2; font-weight: 700; margin: 0 0 2mm; padding: 2mm 2.5mm; break-after: avoid; }}
.photo {{ width: 100%; height: 46mm; object-fit: cover; display: block; margin: 0 0 2mm; }}
.photo.small {{ height: 32mm; margin: 2mm 0; }}
p {{ margin: 0 0 1.6mm; text-align: justify; orphans: 3; widows: 3; font-size: 10.6pt; }}
.dl {{ font-weight: 700; }}
.by {{ font-size: 8.5pt; color: #444; margin-top: 1mm; font-style: italic; }}
'''
    body = f'''
<div class="mast"><img src="masthead.jpg"><div class="mbox"><div class="e">\u0a88-\u0aaa\u0ac7\u0aaa\u0ab0</div><div class="n">\u0a85\u0a82\u0a95 {gnum(issue)}</div><div class="d">{date_s}</div></div></div>
<div class="bar1">\u0aa4\u0a82\u0aa4\u0acd\u0ab0\u0ac0 : \u0ab9\u0ab0\u0ac7\u0ab6 \u0a98\u0ac7\u0aa2\u0abe\u0aaf\u0abe : \u0ab8\u0ab9\u0aa4\u0a82\u0aa4\u0acd\u0ab0\u0ac0 \u0a9c\u0aaf\u0ac7\u0ab6 \u0a98\u0ac7\u0aa2\u0abe\u0aaf\u0abe &nbsp; \u0ab5\u0ab0\u0acd\u0ab7 {gnum(f"{VOLUME:02d}")} \u0a85\u0a82\u0a95 {gnum(issue)} \u0a95\u0a9a\u0acd\u0a9b \u0aa4\u0abe. {date_s}, {wd}, \u0aae\u0acb. \u0aeb\u0aef \u0aef\u0aee\u0ae8\u0aeb\u0ae9 \u0ae6\u0aef\u0ae7\u0aea\u0ae9, \u0aee\u0ae8\u0aec\u0aea\u0aec \u0aea\u0aea\u0aea\u0aed\u0aeb</div>
<div class="bar2"><span>Editor : Haresh Dhaiyda, Volume {VOLUME} Issue {issue} KUTCH &nbsp; Date : {d.strftime("%d-%m-%Y")}</span><span>Mo. +91 98253 09143, 82646 44475</span></div>
{lead_block}
<div class="cols">{stories}</div>
'''
    return f'<!doctype html><html><head><meta charset="utf-8"><style>{css}</style></head><body>{body}</body></html>'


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
    newest = posts[0].get('id', '') + '|' + posts[0].get('createdAt', '')
    if state['editions'] and not a.force and state['editions'][0].get('newest') == newest:
        print('no new news since last edition. skipping')
        return 0

    ist = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
    d = datetime.date.fromisoformat(a.date) if a.date else datetime.datetime.now(ist).date()
    ds = d.isoformat()
    existing = next((e for e in state['editions'] if e['date'] == ds), None)
    issue = existing['issue'] if existing else (max([e['issue'] for e in state['editions']], default=FIRST_ISSUE - 1) + 1)

    folder = out / 'editions' / ds
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    pdf = folder / f'kutchhnusuraj-{ds}.pdf'
    HTML(string=build_html(posts, cats, d, issue), base_url=str(ROOT) + '/').write_pdf(str(pdf))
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
        'title': f'\u0a85\u0a82\u0a95 {gnum(issue)} \u2022 {gnum(d.strftime("%d-%m-%Y"))}',
        'pdf': f'{SITE}/editions/{ds}/{pdf.name}',
        'pages': [f'{SITE}/editions/{ds}/{n}' for n in norm],
    }
    state['editions'] = [entry] + [e for e in state['editions'] if e['date'] != ds]
    state['editions'].sort(key=lambda e: e['date'], reverse=True)
    for old in state['editions'][KEEP_EDITIONS:]:
        shutil.rmtree(out / 'editions' / old['date'], ignore_errors=True)
    state['editions'] = state['editions'][:KEEP_EDITIONS]
    (out / 'editions.json').write_text(json.dumps(state, ensure_ascii=False, indent=1), 'utf-8')
    (out / 'latest.json').write_text(json.dumps(state['editions'][0], ensure_ascii=False, indent=1), 'utf-8')
    print(f'edition {ds} issue {issue}: {len(posts)} news, {len(norm)} pages')
    return 0


if __name__ == '__main__':
    sys.exit(main())
