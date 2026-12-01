#!/usr/bin/env python3
"""Shape a paper model into the case's output_contract.

The contract is read from case.json. Field names are matched by meaning, the
declared JSON type is preserved, and every field without a real extractor is
filled with an empty value plus a recorded uncertainty rather than invented text.
"""
import argparse
import json
import re
from pathlib import Path

CJK = re.compile(r'[\u3400-\u9fff]')


def normalize(name):
    return re.sub(r'[^a-z0-9]', '', str(name).lower())


def contract_fields(case):
    contract = case.get('output_contract')
    if not isinstance(contract, dict):
        return []
    if isinstance(contract.get('schema'), dict):
        contract = contract['schema']
    if isinstance(contract.get('properties'), dict):
        return [{'name': name, 'desc': desc} for name, desc in contract['properties'].items()]
    for key in ('fields', 'required_fields', 'required'):
        value = contract.get(key)
        if isinstance(value, dict):
            return [{'name': name, 'desc': desc} for name, desc in value.items()]
        if isinstance(value, list):
            fields = []
            for item in value:
                if isinstance(item, str):
                    fields.append({'name': item, 'desc': {}})
                elif isinstance(item, dict):
                    name = item.get('name') or item.get('field') or item.get('key')
                    if name:
                        fields.append({'name': name,
                                       'desc': {k: v for k, v in item.items()
                                                if k not in ('name', 'field', 'key')}})
            return fields
    if all(isinstance(key, str) for key in contract) and contract:
        return [{'name': name, 'desc': desc} for name, desc in contract.items()]
    return []


def kind_of(desc):
    if isinstance(desc, str) and desc in ('string', 'array', 'object', 'integer', 'number', 'boolean'):
        return desc
    if isinstance(desc, dict):
        declared = desc.get('type')
        if isinstance(declared, str):
            return declared
        if isinstance(declared, list) and declared:
            return declared[0]
        if 'properties' in desc:
            return 'object'
        if 'items' in desc:
            return 'array'
        if 'enum' in desc and isinstance(desc['enum'], list) and desc['enum']:
            return type(desc['enum'][0]).__name__
    return None


def _paragraphs(model):
    return [{'id': block.get('id'), 'text': block.get('text'), 'page': block.get('page'),
             'pages': block.get('pages'), 'bbox': block.get('bbox'),
             'line_ids': block.get('line_ids'), 'cross_page': block.get('cross_page', False)}
            for block in model.get('blocks') or [] if block.get('type') == 'paragraph']


def _section_payload(section):
    return {'id': section.get('id'), 'level': section.get('level'),
            'title': section.get('title'), 'number': section.get('number'),
            'page': section.get('page'), 'bbox': section.get('bbox'),
            'paragraphs': [{'text': block.get('text'), 'page': block.get('page'),
                            'bbox': block.get('bbox'), 'line_ids': block.get('line_ids')}
                           for block in section.get('paragraphs') or []
                           if block.get('type') == 'paragraph'],
            'children': [_section_payload(child) for child in section.get('children') or []]}


def _plain_text(model):
    document = model.get('document') or {}
    lines = []
    if (document.get('title') or {}).get('text'):
        lines.extend([document['title']['text'], ''])
    if (document.get('abstract') or {}).get('text'):
        lines.extend([document['abstract']['text'], ''])

    def emit(section):
        if section.get('title'):
            lines.append(section['title'])
        for block in section.get('paragraphs') or []:
            if block.get('type') == 'paragraph':
                lines.append(block.get('text', ''))
        for child in section.get('children') or []:
            emit(child)

    for section in model.get('sections') or []:
        emit(section)
    for entry in model.get('references') or []:
        lines.append(entry.get('text', ''))
    return '\n'.join(line for line in lines if line is not None)


def value_for(name, model):
    key = normalize(name)
    document = model.get('document') or {}
    if key in ('title', 'papertitle', 'articletitle', 'documenttitle', 'name'):
        return (document.get('title') or {}).get('text')
    if key in ('authors', 'author', 'authorlist', 'authorsnames'):
        return [item.get('text') for item in document.get('authors') or []]
    if key in ('affiliations', 'affiliation', 'institutions', 'authoraffiliations'):
        return [item.get('text') for item in document.get('affiliations') or []]
    if key in ('abstract', 'summary'):
        return (document.get('abstract') or {}).get('text')
    if key in ('keywords', 'keywordslist', 'keyterms'):
        return document.get('keywords') or []
    if key in ('doi', 'digitalobjectidentifier'):
        return document.get('doi')
    if key in ('sections', 'sectiontree', 'outline', 'structure', 'documentstructure'):
        return [_section_payload(section) for section in model.get('sections') or []]
    if key in ('headings', 'sectionheadings', 'toc'):
        return [{'title': section.get('title'), 'level': section.get('level'),
                 'page': section.get('page'), 'bbox': section.get('bbox')}
                for section in model.get('sections') or []]
    if key in ('paragraphs', 'body', 'bodytext', 'textblocks', 'blocks', 'content'):
        return _paragraphs(model)
    if key in ('text', 'fulltext', 'plaintext', 'rawtext', 'markdown'):
        return _plain_text(model)
    if key in ('tables', 'tablelist', 'tabledata'):
        return [{k: v for k, v in table.items() if k not in ('html',)} for table in model.get('tables') or []]
    if key in ('tablesmarkdown', 'tableshtml'):
        return [table.get('markdown' if key.endswith('markdown') else 'html') or ''
                for table in model.get('tables') or []]
    if key in ('figures', 'figurelist', 'images', 'figuresandcaptions'):
        return model.get('figures') or []
    if key in ('equations', 'formulas', 'math', 'formulalist'):
        return model.get('equations') or []
    if key in ('references', 'bibliography', 'citations', 'referencelist'):
        return model.get('references') or []
    if key in ('footnotes', 'notes'):
        return model.get('footnotes') or []
    if key in ('runningheads', 'headers', 'headersfooters'):
        return model.get('marginalia') or {}
    if key in ('pagecount', 'pagescount', 'numberofpages', 'npages', 'totalpages'):
        return (model.get('source') or {}).get('page_count')
    if key in ('pages', 'pagerange', 'processedpages'):
        return (model.get('source') or {}).get('pages_processed') or []
    if key in ('sources', 'source', 'material', 'inputfiles', 'inputs'):
        return [model.get('source') or {}]
    if key in ('artifacts', 'files', 'outputs'):
        return model.get('artifacts') or []
    if key in ('uncertainties', 'limitations', 'unresolved', 'unknowns', 'notes'):
        return _uncertainties(model)
    if key in ('changerecords', 'changes', 'changelog', 'provenance'):
        return _changes(model)
    if key in ('verification', 'selfcheck', 'qc', 'quality'):
        return model.get('verification') or {}
    if key in ('readingorder', 'order'):
        return [block.get('id') for block in model.get('blocks') or []]
    if key in ('language', 'lang'):
        text = _plain_text(model)
        return 'zh' if len(CJK.findall(text)) / max(1, len(text)) > 0.15 else 'en'
    if key in ('status', 'outcome'):
        return _status(model)
    if key in ('metadata', 'info', 'header'):
        return model.get('document') or {}
    if key in ('coverage', 'statistics', 'stats'):
        return model.get('coverage') or {}
    return None


def _status(model):
    report = model.get('verification') or {}
    return 'complete' if report.get('status') == 'pass' else 'partial'


def _uncertainties(model):
    notes = list(model.get('warnings') or [])
    report = model.get('verification') or {}
    for check in report.get('checks') or []:
        if check.get('status') != 'pass':
            notes.append(f"{check['id']}: {check['detail']}")
    document = model.get('document') or {}
    if not (document.get('abstract') or {}).get('text'):
        notes.append('Abstract text was not recognised; the field is empty rather than guessed.')
    if not model.get('tables'):
        notes.append('No table structure was recovered for this document.')
    if not model.get('equations'):
        notes.append('No numbered equation was recovered for this document.')
    notes.append('Layout, reading order and table cells are recovered from geometry; '
                 'named entities and scientific claims still require source review.')
    return notes


def _changes(model):
    runtime = model.get('runtime') or {}
    report = model.get('verification') or {}
    return [{'step': 'extract', 'tool': 'pdfplumber', 'detail': 'page text, word boxes and rules'},
            {'step': 'layout', 'tool': 'column projection + band ordering',
             'detail': f"{len(model.get('sections') or [])} sections, "
                       f"{(model.get('coverage') or {}).get('paragraphs', 0)} paragraphs"},
            {'step': 'structure', 'tool': 'geometry + typography',
             'detail': f"{len(model.get('tables') or [])} tables, {len(model.get('figures') or [])} figures, "
                       f"{len(model.get('equations') or [])} equations, "
                       f"{len(model.get('references') or [])} references"},
            {'step': 'verify', 'tool': 'verify.py',
             'detail': f"{report.get('passed', 0)} passed, {report.get('warned', 0)} warnings, "
                       f"{report.get('failed', 0)} failed"},
            {'step': 'timing', 'tool': 'build_paper.py',
             'detail': f"{runtime.get('seconds', 'n/a')} s"}]


def _coerce(value, kind, name, notes):
    if value is None or kind is None:
        if value is None:
            notes.append(f'No extractor matched the field "{name}"; an empty value is reported.')
            return {'string': '', 'array': [], 'object': {}, 'integer': 0, 'number': 0,
                    'boolean': False}.get(kind)
        return value
    if kind == 'array' and not isinstance(value, list):
        return [value]
    if kind == 'string' and not isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if kind == 'integer' and isinstance(value, float):
        return int(round(value))
    if kind == 'object' and not isinstance(value, dict):
        return {'value': value}
    return value


def build(case, model, output_dir, artifacts=()):
    fields = contract_fields(case)
    notes = []
    result = {}
    for field in fields:
        name, desc = field['name'], field['desc']
        result[name] = _coerce(value_for(name, model), kind_of(desc), name, notes)
    base = {'case_id': case.get('case_id'), 'status': _status(model),
            'sources': [model.get('source') or {}],
            'artifacts': list(artifacts) or model.get('artifacts') or [],
            'uncertainties': _uncertainties(model) + notes,
            'change_records': _changes(model),
            'verification': model.get('verification') or {},
            'producer': model.get('producer')}
    for key, value in base.items():
        if key == 'case_id':
            result[key] = value
        elif key not in result:
            result[key] = value
    # case_id is identity: keep the original value and type, and record a type conflict.
    declared = next((field['desc'] for field in fields if field['name'] == 'case_id'), None)
    kind = kind_of(declared)
    original = case.get('case_id')
    if kind and original is not None and kind_of({'type': type(original).__name__}) != kind:
        notes.append(f'case.json types case_id as {type(original).__name__} while the contract '
                     f'declares {kind}; the original value and type are preserved.')
    # Keep contract field order first, then universal fields.
    if notes:
        result['uncertainties'] = list(result.get('uncertainties') or []) + notes
    ordered = {field['name']: result[field['name']] for field in fields}
    for key, value in result.items():
        if key not in ordered:
            ordered[key] = value
    return ordered


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case', type=Path)
    parser.add_argument('paper', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--patch', type=Path, help='JSON object merged over the assembled result.')
    args = parser.parse_args()
    case = json.loads(args.case.read_text(encoding='utf-8-sig'))
    model = json.loads(args.paper.read_text(encoding='utf-8'))
    artifacts = [path.name for path in (args.paper.parent).glob('*') if path.is_file()]
    result = build(case, model, args.output.parent, artifacts)
    if args.patch and args.patch.is_file():
        patch = json.loads(args.patch.read_text(encoding='utf-8-sig'))
        if isinstance(patch, dict):
            result.update(patch)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'case_id': result.get('case_id'), 'status': result.get('status'),
                      'fields': len([field for field in contract_fields(case)]),
                      'output': str(args.output)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
