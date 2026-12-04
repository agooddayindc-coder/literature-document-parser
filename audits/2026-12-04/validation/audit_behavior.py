"""Local stress/real-page checks, not an Agent A/B test or official score.

Raw PDFs and results stay outside the submitted Skill. Real-page anchors were
selected by looking at page images, not by using the parser's output as truth.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def fixture(mod, root, columns):
    doc = mod.open()
    page = doc.new_page(width=630, height=800)
    expected = []
    for band, top in enumerate((140, 410)):
        # Each heading spans all the intended columns; native paint order is
        # deliberately interleaved to stress the reading-order mechanism.
        marker = f'H{band}'
        page.insert_text((45, top - 35), marker + ' A spanning heading joining every column in this scientific example', fontsize=13)
        expected.append(marker)
        for col in range(columns):
            expected.extend(f'B{band}C{col}R{i:02}' for i in range(8))
        for i in range(8):
            for col in range(columns):
                marker = f'B{band}C{col}R{i:02}'
                page.insert_text((45 + col * (540 / columns), top + i * 18), marker + ' native source line.', fontsize=8)
    path = root / f'columns-{columns}.pdf'
    doc.save(path)
    doc.close()
    return path, expected


def metrics(actual, expected):
    rank = {x: i for i, x in enumerate(expected)}
    seen = [rank[x] for x in actual if x in rank]
    errors = sum(x > y for i, x in enumerate(seen) for y in seen[i+1:])
    return {'missing': sorted(set(expected)-set(actual)),
            'duplicates': len(actual)-len(set(actual)),
            'inversions': errors, 'pairs': len(expected)*(len(expected)-1)//2,
            'exact': actual == expected}


def compare(flow, page, expected, marker=False):
    rows = {r['id']: r for r in page['lines']}
    wanted = set(expected)
    convert = (lambda r: r['text'].split()[0]) if marker else (lambda r: r['id'])
    methods = {
        'native_pdf_order': lambda: page['lines'],
        'simple_y_x_sort': lambda: flow.row_order(page['lines']),
        'skill_order': lambda: [rows[k] for k in flow.order_page(page, set())['body_order']]
    }
    out = {}
    for name, fn in methods.items():
        times = []
        for _ in range(3):
            t = time.perf_counter(); actual = fn(); times.append(1000*(time.perf_counter()-t))
        selected = [convert(r) for r in actual if convert(r) in wanted]
        out[name] = {**metrics(selected, expected), 'median_sort_ms_3_runs': round(statistics.median(times),4)}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--skill', default=str(ROOT/'submission'))
    ap.add_argument('--tag', default='fixed')
    args = ap.parse_args()
    skill = Path(args.skill)
    flow = load_module(skill/'scripts/pdf_flow.py', 'audit_flow')
    delivery = load_module(skill/'scripts/check_delivery.py', 'audit_delivery')
    fitz = flow.fitz_module()
    out = ROOT/'validation'/('behavior-'+args.tag)
    out.mkdir(parents=True,exist_ok=True)
    checks, commands, benchmarks = [], [], {}

    def check(name, ok, detail=None):
        checks.append({'name':name, 'pass':bool(ok), 'detail':detail})

    def cli(command, pdf, dest, *extra):
        run = subprocess.run([sys.executable,str(skill/'scripts/pdf_flow.py'),command,
                              '--pdf',str(pdf),'--out',str(dest),*extra],capture_output=True,
                             text=True,encoding='utf-8')
        commands.append({'command':command, 'input':str(pdf), 'exit':run.returncode,
                         'stdout':run.stdout,'stderr':run.stderr})
        return run

    # Fake failing executable that still prints a version must be unavailable.
    fake = subprocess.CompletedProcess([],1,b'pdftotext version 99\npdfinfo version 99\npdftoppm version 99',b'failed')
    with patch.object(flow.shutil,'which',return_value='fake'), patch.object(flow.subprocess,'run',return_value=fake):
        check('nonzero_exit_backend_probe_rejected',not flow.poppler_versions())
    fake = subprocess.CompletedProcess([],0,b'unrelated wrapper',b'')
    with patch.object(flow.shutil,'which',return_value='fake'), patch.object(flow.subprocess,'run',return_value=fake):
        check('unrecognized_backend_probe_rejected',not flow.poppler_versions())

    for cols in (2,3):
        pdf, expected = fixture(fitz,out,cols)
        reader = flow.Reader(pdf,'pymupdf'); page = reader.page(1); reader.close()
        methods = compare(flow,page,expected,True)
        benchmarks[f'synthetic_{cols}_columns'] = {'kind':'constructed_stress_fixture', 'expected':expected, 'methods':methods}
        check(f'{cols}_column_exact_order',methods['skill_order']['exact'],methods)
        for backend in ('pymupdf','pdfplumber','poppler'):
            dest = out/f'{cols}-{backend}'
            run = cli('extract',pdf,dest,'--backend',backend)
            ok = run.returncode == 0
            details = {'exit':run.returncode}
            if ok:
                src = flow.read_json(dest/'source.json'); parsed = flow.read_json(dest/'parsed.json')
                lookup = {z['id']:z['text'].split()[0] for z in src['pages'][0]['lines']}
                actual = [lookup[x] for x in parsed['pages'][0]['body_order']]
                details['order'] = metrics(actual,expected)
                ok = actual == expected and cli('audit',pdf,dest).returncode == 0
            check(f'{cols}_column_{backend}_roundtrip',ok,details)

    # A blank middle page cannot prevent later native-text pages from delivery.
    pdf=out/'mixed-blank.pdf'; doc=fitz.open()
    for text in ('First page source','','Third page source'):
        p=doc.new_page()
        if text:p.insert_text((50,100),text)
    doc.save(pdf);doc.close()
    dest=out/'mixed-blank';run=cli('extract',pdf,dest)
    ok=run.returncode==0
    if ok:
        src=flow.read_json(dest/'source.json');parsed=flow.read_json(dest/'parsed.json')
        ok=src['extraction_complete'] and len(src['pages'])==3 and any('no_body_text' in x for x in parsed['pages'][1]['issues'])
    check('blank_middle_page_preserves_later_pages',ok)

    # Source line preservation must hold even when everything is peripheral.
    page={'page':1,'width':600,'height':800,'rotation':0,'images':[],
          'lines':[{'id':'page-number','page':1,'block':0,'bbox':[290,780,300,790],
                    'text':'1','dir':[1,0],'spans':[]}]}
    try:
        result=flow.order_page(page,set())
        check('page_number_only_preserved',result['peripheral_order']==['page-number'] and not result['body_order'])
    except Exception as exc:check('page_number_only_preserved',False,str(exc))

    # Explicitly expose the optional validator boundary, rather than hide it.
    case={'case_id':'test','output_contract':{'type':'object','properties':{'n':{'type':'integer','minimum':1}}}}
    check('installed_schema_validator_rejects_range_error',delivery.check(case,{'case_id':'test','n':-1},out)['status']=='fail')

    annotations=json.loads((ROOT/'validation/real-anchors.json').read_text('utf-8'))
    for docname, desc in annotations['documents'].items():
        source=flow.read_json(ROOT/'validation'/f'{docname}-original'/'source.json')
        check(docname+'_input_hash_matches_annotations',source['input_sha256']==desc['sha256'])
        for key, expected in desc['page_anchors'].items():
            page=source['pages'][int(key)-1]
            benchmarks[f'{docname}_p{key}']={'kind':'visually_selected_prose_anchors_only',
                'input_sha256':source['input_sha256'],'expected':expected,
                'methods':compare(flow,page,expected)}
    report={'kind':'LOCAL_TOOL_COMPARISON_NOT_AGENT_AB_OR_OFFICIAL_SCORE',
            'version':flow.VERSION,'checks':checks,'passed':sum(x['pass'] for x in checks),
            'total':len(checks),'benchmarks':benchmarks,'commands':commands,
            'limitations':annotations['limitations']}
    flow.write_json(out/'results.json',report)
    print(json.dumps({k:report[k] for k in ('version','passed','total','benchmarks')},ensure_ascii=False,indent=2))
    return 0 if all(x['pass'] for x in checks) else 1


if __name__=='__main__':sys.exit(main())
