#!/usr/bin/env python3
"""Regenerate the inline, offline InfoView. Run with Python 3.10+ from the project root."""
import argparse
import hashlib
import html
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUTSIDE = {
    'code2-2': 'Показано состояние доказательства из текста книги. Это пример вывода, а не команда Lean.',
    'code5-11': 'Здесь показано определение встроенного типа Nat. В файле раздела его не объявляют повторно.',
    'code9-36': 'Этот пример приведён только в тексте книги. В файле раздела его нет.',
}
PIECES = re.compile(
    r'<div class="filepath"[^>]*><a href="(?P<file>MIL/[^"]+\.lean)"'
    r'|<div id="(?P<id>code\d+-\d+)" class="snippet(?: long)?"><button [^>]+>[^<]+</button><pre>(?P<code>.*?)</pre>',
    re.S)
ERROR = 1

def sources(page):
    """Match whole, unmodified snippets. They are not always in source order."""
    section = None
    used = set()
    paths = {p.relative_to(ROOT).as_posix() for p in (ROOT / 'MIL').glob('C*/S*.lean')}
    for part in PIECES.finditer(page):
        if part['file']:
            section = part['file']
            if section not in paths:
                raise ValueError(f'Unknown section {section}')
            source = (ROOT / section).read_text(encoding='utf-8')
            continue
        key = part['id']
        if key in used:
            raise ValueError(f'Duplicate {key}')
        used.add(key)
        code = html.unescape(re.sub('<[^>]*>', '', part['code'])).rstrip('\n')
        if key in OUTSIDE and code not in source:
            yield key, None, 0, code
            continue
        matches = list(re.finditer('^' + re.escape(code) + r'(?=\n|$)', source, re.M))
        if len(matches) != 1:
            raise ValueError(f'{key} in {section}: expected one literal match, got {len(matches)}')
        yield key, section, source.count('\n', 0, matches[0].start()) + 1, code
    if len(used) != 696 or len(used) != page.count('class="snippet'):
        raise ValueError(f'Incomplete mapping: {len(used)} snippets')

def plain_json(data):
    # No string can terminate a script tag or be interpreted as HTML on load.
    return json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', r'\u003c')

def map_states(page, states):
    paths = {p.relative_to(ROOT).as_posix() for p in (ROOT / 'MIL').glob('C*/S*.lean')}
    if set(states) != paths or len(paths) != 43:
        raise ValueError('Expected snapshots for all 43 sections')
    for f, source in states.items():
        if source.get('sha256') != hashlib.sha256((ROOT / f).read_bytes()).hexdigest():
            raise ValueError(f'Outdated snapshots for {f}')
        failures = [d for d in source['messages'] if d['severity'] == ERROR]
        if failures:
            raise ValueError(f'{f}: {failures[0]}')
    after, before, extra = {}, {}, {}
    for key, path, start, code in sources(page):
        if path is None:
            extra[key] = {str(n): {'note': OUTSIDE[key]} for n in range(1,len(code.splitlines())+1)}
            continue
        source = states[path]
        for local, line in enumerate(code.splitlines(),1):
            if not line.strip():
                continue
            n = start + local - 1
            r = str(n)
            a = source['goals'].get(r)
            b = source['before'].get(r)
            meta = {}
            if n in source['holes']:
                meta['hole'] = True
                a = a or b
                if not a or '⊢' not in a:
                    raise ValueError(f'No goal for the hole in {key}, line {local}')
                b = None
            if a:
                after.setdefault(key, {})[str(local)] = a
            if b and b != a:
                before.setdefault(key, {})[str(local)] = b
            diagnostic = [d['text'].strip() for d in source['messages']
                          if d['line'] == n and d['text'].strip() not in
                          {'declaration uses `sorry`', 'Goals accomplished!'}]
            if diagnostic:
                meta['messages'] = '\n\n'.join(dict.fromkeys(diagnostic))
            if not (a or b or diagnostic):
                term = source.get('terms', {}).get(r)
                if term:
                    meta['term'] = [term['token'],term['goal']]
            types = source.get('hover', {}).get(r, [])
            signatures = [t['type'] for t in types if t['type'] not in diagnostic]
            if signatures:
                meta['types'] = list(dict.fromkeys(signatures))
            if not (a or b or meta):
                if line.strip().startswith('export '):
                    meta['note'] = 'Команда export позволяет использовать указанные в скобках имена без префикса. Целей доказательства здесь нет.'
                elif line.strip().startswith('attribute [simp]'):
                    meta['note'] = 'Здесь указанные леммы добавляются в набор правил упрощения simp. Целей доказательства нет.'
            if meta:
                extra.setdefault(key, {})[str(local)] = meta
    return {'data': after, 'before': before, 'extra': extra}

def report(mapped):
    rows = {k:{(block, row) for block, data in mapping.items() for row in data}
            for k, mapping in mapped.items()}
    active = set.union(*rows.values())
    print('Snippets with data or notes:',len({b for b,n in active}))
    print('Rows:',len(active),'goals:',len(rows['data'] | rows['before']))
    for k in ['hole','types','term','messages','note']:
        print(k,sum(k in v for b in mapped['extra'].values() for v in b.values()))
    if len(rows['data'])<500 or len(mapped['data'])<200:
        raise ValueError('Not enough Lean goal states. Check the build environment.')
    demo = mapped['data'].get('code2-1', {})
    if '⊢' not in demo.get('2','') or demo.get('3')!='Нет целей':
        raise ValueError(f'Unexpected goal states in section 2.1: {demo}')
    if not any(x.get('messages') for x in mapped['extra'].get('code1-1',{}).values()):
        raise ValueError('Missing output of the first #eval')

def render(page, mapped):
    def insert(text, tag, marker, content):
        start, end = f'<!-- mil-info-{marker}-start -->', f'<!-- mil-info-{marker}-end -->'
        if text.count(start)!=text.count(end) or text.count(start)>1:
            raise ValueError(f'Invalid {marker} boundaries')
        if start in text:
            return text[:text.index(start)]+start+content+end+text[text.index(end)+len(end):]
        if text.count(tag)!=1:
            raise ValueError(f'No unique anchor for {marker}')
        return text.replace(tag, start+content+end+tag)
    css = (HERE / 'frontend.css').read_text(encoding='utf-8')
    js = (HERE / 'frontend.js').read_text(encoding='utf-8')
    data = ''.join(f'<script type="application/json" id="mil-info-{k}">{plain_json(v)}</script>\n'
                   for k,v in mapped.items())
    page = insert(page, '</head>', 'style', '<style>\n'+css+'</style>\n')
    page = insert(page, '</body>', 'script', data+'<script>\n'+js+'</script>\n')
    hint = 'Выберите строку кода, чтобы открыть InfoView. Стрелки ↑ и ↓ меняют строку, Esc закрывает панель.'
    if hint not in page:
        page = page.replace('<div class="hint">', '<div class="hint">'+hint+' ',1)
    return page

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--states',type=Path,help='Reuse snapshots from extractor.py')
    parser.add_argument('--output',type=Path,default=ROOT/'index.html')
    args=parser.parse_args()
    page=(ROOT/'index.html').read_text(encoding='utf-8')
    with tempfile.TemporaryDirectory() as work:
        source=args.states or Path(work)/'states.json'
        if not args.states:
            subprocess.run(['lake','build','MIL.Common'],cwd=ROOT,check=True)
            subprocess.run([sys.executable,str(HERE/'extractor.py'),'--root',str(ROOT),
                            '--out',str(source),'--no-build'],cwd=ROOT,check=True)
        snapshots=json.loads(source.read_text(encoding='utf-8'))
    mapped=map_states(page, snapshots)
    report(mapped)
    result=render(page,mapped)
    assert render(result,mapped)==result
    tmp=args.output.with_suffix('.html.tmp')
    tmp.write_text(result,encoding='utf-8')
    tmp.replace(args.output)
    print(args.output)

if __name__=='__main__':
    main()
