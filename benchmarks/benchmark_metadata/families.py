"""Dataset tiles of the explore page (explore design, rounds 1 to 4).

A tile is a "dataset" on the page; the code calls it a ``family`` and its benchmarks
``variants``. The functions here are pure: they take the rows that
``views.explore`` reads and give the template its context. They read no table and
must not import ``brainscore_core``. Only the benchmarks that the page shows reach
this module, so every chip and fact describes shown benchmarks only.
"""
import re

from django.utils.text import slugify

from .card import doi_url
from .filters import REGION_ORDER, SPECIES_ORDER
from .labels import display_label

# Owner decision 3: a dataset ``<base> (<qualifier>)`` joins the dataset ``<base>`` only when
# ``<base>`` is in this table; the qualifier is a group heading in the benchmark list.
FAMILY_BASES = {
    'NSD': ('Preparation', 'preparations'),
    'Marques2020': ('Source dataset', 'source datasets'),
}
KIND_ORDER = ('neural', 'behavioral', 'engineering', 'other')
KIND_LABELS = {'neural': 'Neural', 'behavioral': 'Behavioral', 'engineering': 'Engineering', 'other': 'Other'}
# The child of the domain root that names the kind of a benchmark with no record.
KIND_PARENTS = {'neural': 'neural_{}', 'behavioral': 'behavior_{}', 'engineering': 'engineering_{}'}

# Owner decision 7: short words from the free text of the record, first match wins.
METHOD_WORDS = (
    ('fMRI', 'fMRI'), ('ECoG', 'ECoG'), ('EEG', 'EEG'), ('MEG', 'MEG'),
    ('Neuropixels', 'Neuropixels'), ('Utah', 'Utah array'), ('lectrophysiology', 'Ephys'),
)
METRIC_WORDS = {
    'Unbiased linear CKA': 'CKA',
    'value_delta on accuracy-delta integral': 'Value delta',
    'Condition accuracy Pearson r': 'Condition accuracy r',
    '|Pearson r| with human RT': 'Pearson r (RT)',
    'Odd-one-out match accuracy': 'Odd-one-out accuracy',
}
PUBLIC_WORDS = (('yes', 'public'), ('partial', 'partly public'), ('no', 'private'))
SEPARATORS = '._-'
CUTS = '.-'  # a prefix ends at these; ``_`` joins words (``error_consistency``)


def family_key(dataset):
    """``(family, group)`` of a ``/common/dataset`` value."""
    match = re.match(r'^(.+?) \(([^)]+)\)$', dataset or '')
    if match and match.group(1) in FAMILY_BASES:
        return match.group(1), match.group(2)
    return dataset, None


def short_method(text):
    if not isinstance(text, str) or not text:
        return None
    for word, label in METHOD_WORDS:
        if word in text:
            return label
    return text


def short_metric(text):
    if not isinstance(text, str) or not text:
        return None
    head = re.sub(r'\(.*?\)', '', text.split(',')[0]).strip()
    head = re.sub(r'\s+(α=\S+|\d+ components)$', '', head)
    return METRIC_WORDS.get(head, head)


def identifier_prefix(identifier):
    """``Allen2022_fmri_surface.V1-ridge`` -> ``Allen2022``: the first author-year part."""
    for part in re.split(r'[._-]', identifier):
        match = re.match(r'^([A-Za-z]+\d{4})', part)
        if match:
            return match.group(1)
    return None


def kind_of(identifier, parents, domain):
    """The kind of a benchmark with no record, from its visible ancestors."""
    roots = {pattern.format(domain): kind for kind, pattern in KIND_PARENTS.items()}
    node, seen = identifier, set()
    while node and node not in seen:
        seen.add(node)
        if node in roots:
            return roots[node]
        node = parents.get(node)
    return 'other'


def engineering_key(identifier, parents, domain):
    """The ancestor directly under ``engineering_<domain>``, or the benchmark itself."""
    root, node = f'engineering_{domain}', identifier
    while parents.get(node) and parents[node] != root:
        node = parents[node]
    return node if parents.get(node) == root else identifier


def _stated(value):
    return value if value not in (None, '') else None


def _ceiling(value):
    if not isinstance(value, (int, float)):
        return None
    return ('%.3f' % value).rstrip('0').rstrip('.')


def _number(value):
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return f'{value:,}' if isinstance(value, int) else f'{value:g}'


def _range(values, unit=''):
    numbers = [value for value in values if isinstance(value, (int, float)) and not isinstance(value, bool)]
    if not numbers:
        return None
    low, high = min(numbers), max(numbers)
    text = _number(low) if low == high else f'{_number(low)}–{_number(high)}'
    return f'{text} {unit}'.strip()


def _unique(values):
    out = []
    for value in values:
        if value not in (None, '') and value not in out:
            out.append(value)
    return out


def variant(benchmark, record, group=None):
    """One shown benchmark: its scoring row and the values of its record (or None)."""
    record = record or {}
    sites = record.get('sites')
    sites_number = sites if isinstance(sites, (int, float)) and not isinstance(sites, bool) else None
    return {
        'identifier': benchmark['identifier'],
        'instance': benchmark['id'],
        'version': benchmark['version'],
        'ceiling': _ceiling(benchmark.get('ceiling')),
        'group': group,
        'has_record': bool(record),
        'has_card': bool(record.get('has_card')),
        'region': record.get('brain_region'),
        'species': record.get('species'),
        'public': record.get('data_public'),
        'stimuli': record.get('stimulus_count'),
        'summary': _stated(record.get('summary')),
        'metric_full': _stated(record.get('metric')),
        'metric': short_metric(record.get('metric')),
        'method': short_method(record.get('modality')),
        'paradigm': _stated(record.get('paradigm')) if isinstance(record.get('paradigm'), str) else None,
        'subjects': record.get('subjects') if isinstance(record.get('subjects'), (int, float)) else None,
        'degrees': record.get('degrees') if isinstance(record.get('degrees'), (int, float)) else None,
        'citation': record.get('citation') if isinstance(record.get('citation'), str) else None,
        'doi': doi_url(record.get('doi')),
        'sample_key': f"{benchmark['identifier']}_v{benchmark['version']}",
        'sites': sites_number,
        'sites_text': f"{_number(sites_number)} {record.get('sites_unit') or ''}".strip()
        if sites_number is not None else None,
    }


def public_chip(values):
    """The public data chip of shown benchmarks: ``(text, css class)`` or None.

    The one place for this chip; a later job may split it into data and stimuli.
    """
    counts = [(sum(1 for value in values if value == token), word) for token, word in PUBLIC_WORDS]
    counts = [(n, word) for n, word in counts if n]
    if not counts:
        return None
    if len(counts) == 1:
        word = counts[0][1]
        return {'public': ('Public data', ''), 'private': ('Private data', 'is-private'),
                'partly public': ('Partly public', 'is-partial')}[word]
    private = any(word == 'private' for _, word in counts)
    return ' · '.join(f'{n} {word}' for n, word in counts), 'is-partial' if private else ''


def _common_prefix(texts):
    """The longest common start that ends at a separator or where a year ends."""
    prefix = texts[0] if texts else ''
    for text in texts:
        while not text.startswith(prefix):
            prefix = prefix[:-1]

    def cut_ok(text):
        nxt, last = text[len(prefix):len(prefix) + 1], prefix[-1:]
        return not nxt or nxt in CUTS or last in CUTS or (last.isdigit() and nxt.isalpha())
    while prefix and not all(cut_ok(text) for text in texts):
        prefix = prefix[:-1]
    return prefix


def _trim(text):
    return text.strip(SEPARATORS)


def _region_split(variants):
    """Row = region, column = the identifier without its region part; None when it does not apply."""
    pairs = []
    for v in variants:
        if v['region'] not in REGION_ORDER[:4]:
            return None
        label = display_label(v['region'])
        pattern = re.compile(r'\.' + re.escape(label) + r'(?=[._-]|$)')
        if not pattern.search(v['identifier']):
            return None
        pairs.append((label, pattern.sub('', v['identifier'], count=1)))
    prefix = _common_prefix([col for _, col in pairs])
    return [(row, _trim(col[len(prefix):])) for row, col in pairs]


def _dash_split(rest, rule):
    if rule == 'none' or '-' not in rest:
        return '', rest
    cut = rest.index('-') if rule == 'first' else rest.rindex('-')
    return rest[:cut], rest[cut + 1:]


def layout(variants):
    """``{'cols': [...], 'rows': [{'name', 'cells'}]}`` for a matrix, or ``{'cells': [...]}`` for a list.

    Display only: the identifier text decides, and every odd case falls back to a list.
    """
    if len(variants) == 1:  # the metric part, as a matrix header would show it, else the identifier
        identifier = variants[0]['identifier']
        return {'cells': [dict(variants[0], name=identifier.rsplit('-', 1)[-1] or identifier)]}
    pairs = _region_split(variants)
    if pairs is not None:
        order = [display_label(region) for region in REGION_ORDER]
        ranked = sorted(zip(pairs, variants), key=lambda item: order.index(item[0][0]))
        pairs, variants = [pair for pair, _ in ranked], [v for _, v in ranked]
    else:
        prefix = _common_prefix([v['identifier'] for v in variants])
        rests = [_trim(v['identifier'][len(prefix):]) or v['identifier'] for v in variants]
        pairs = None
        for rule in ('first', 'last'):
            candidate = [_dash_split(rest, rule) for rest in rests]
            rows, cols = list(dict.fromkeys(r for r, _ in candidate)), list(dict.fromkeys(c for _, c in candidate))
            # a full grid with no empty row name: a matrix, or a list when one part varies
            if len(set(candidate)) == len(candidate) == len(rows) * len(cols) and '' not in rows:
                pairs = candidate
                break
        if pairs is None:
            pairs = [('', rest) for rest in rests]
    rows, cols = list(dict.fromkeys(r for r, _ in pairs)), list(dict.fromkeys(c for _, c in pairs))
    if '' in cols and len(cols) > 1:
        cols = [c for c in cols if c] + ['']
    if len(rows) > 1 and len(cols) > 1 and len(set(pairs)) == len(pairs):
        cell = {pair: v for pair, v in zip(pairs, variants)}
        return {'cols': [c or '(base)' for c in cols],
                'rows': [{'name': row, 'cells': [cell.get((row, col)) for col in cols]} for row in rows]}
    cells = []
    for (row, col), v in zip(pairs, variants):
        name = row if len(rows) > 1 and len(cols) == 1 else col if len(cols) > 1 and len(rows) == 1 \
            else '-'.join(part for part in (row, col) if part)
        cells.append(dict(v, name=name or v['identifier']))
    return {'cells': cells}


def dataset_fact(values, show):
    """The one rule for every dataset-level fact and chip of a tile or panel.

    ``values`` has one entry for each shown benchmark of the dataset; ``None`` or ``''``
    means that the benchmark does not state the value. ``show`` makes the text from the
    stated values (a range of numbers, or a list of words in page order).

    - Every benchmark states it and they agree: the single value.
    - Every benchmark states it and they differ: the range or the list.
    - Only some benchmarks state it: the same text with the qualifier
      "(<stated> of <total> benchmarks)", so the page does not show it as a fact of the
      whole dataset (``fact_text`` adds it).
    - No benchmark states it: None, and the fact is left out.
    """
    stated = [value for value in values if value not in (None, '')]
    if not stated:
        return None
    value = show(stated)
    if value in (None, '', []):
        return None
    return {'value': value, 'stated': len(stated), 'total': len(values)}


def fact_qualifier(fact, short=False):
    """The qualifier of a fact that only some benchmarks state, else ``''``; ``short`` for a tile."""
    if not fact or fact['stated'] == fact['total']:
        return ''
    return f"({fact['stated']} of {fact['total']}{'' if short else ' benchmarks'})"


def fact_text(fact, join=' · ', short=False):
    """Text of a fact of ``dataset_fact`` with its qualifier."""
    if not fact:
        return None
    value = fact['value']
    text = join.join(value) if isinstance(value, list) else value
    return f'{text} {fact_qualifier(fact, short)}'.strip()


def _words(fact):
    """The stated words of a list fact, for the search text and the counts."""
    return list(fact['value']) if fact and isinstance(fact['value'], list) else []


def _facts(variants):
    def fact(key, show):
        return dataset_fact([v[key] for v in variants], show)

    def regions(stated):
        ordered = [r for r in REGION_ORDER if r in stated] + _unique([r for r in stated if r not in REGION_ORDER])
        return [display_label(r) for r in ordered]

    def species(stated):
        return [display_label(s) for s in sorted(_unique(stated), key=lambda s: (s not in SPECIES_ORDER, s))]

    def summary(stated):  # prose has no range or list: it shows only when every benchmark agrees
        texts = _unique(stated)
        return texts[0] if len(texts) == 1 and len(stated) == len(variants) else None
    tokens = [token for token, _ in PUBLIC_WORDS]
    return {
        'regions': fact('region', regions),
        'species': fact('species', species),
        'species_tokens': _unique([v['species'] for v in variants]),
        'methods': fact('method', _unique),
        'metrics': fact('metric', _unique),
        'paradigm': fact('paradigm', _unique),
        'subjects': fact('subjects', lambda stated: _range(stated, 'subjects')),
        'stimuli': fact('stimuli', lambda stated: _range(stated, 'stimuli')),
        'degrees': fact('degrees', lambda stated: _range(stated) and _range(stated) + '°'),
        'sites': fact('sites', _range),
        'citations': fact('citation', lambda stated: _unique([re.sub(r' \(data\)$', '', c) for c in stated])),
        'summary': fact('summary', summary),
        'public': dataset_fact([v['public'] if v['public'] in tokens else None for v in variants], public_chip),
        'groups': _unique([v['group'] for v in variants]),
        'no_card': sum(1 for v in variants if not v['has_card']),
        'stimuli_vary': len(_unique([v['stimuli'] for v in variants])) > 1,
    }


def _chips(kind, facts, plural):
    chips = []

    def add(fact, title, css='', text=None):
        text = text or fact_text(fact, short=True)
        if fact and fact['stated'] < fact['total']:
            title += f" (stated by {fact['stated']} of {fact['total']} benchmarks)"
        if text:
            chips.append({'text': text, 'title': title, 'css': css})
    add(facts['species'], 'Species')
    if kind == 'behavioral':
        add(facts['paradigm'], 'Behavioral task')
    else:
        add(facts['regions'], 'Brain region')
        add(facts['methods'], 'Recording method')
    metrics = _words(facts['metrics'])
    if metrics:
        many = len(metrics) > 2 and dict(facts['metrics'], value=f'{len(metrics)} metrics')
        add(many or facts['metrics'], 'Metric: ' + ', '.join(metrics))
    add(facts['subjects'], 'Number of subjects')
    if kind == 'behavioral':
        add(facts['stimuli'], 'Number of stimuli')
    if facts['public']:
        text, css = facts['public']['value']
        add(dict(facts['public'], value=text), 'Is the data public?', css)
    if plural and len(facts['groups']) > 1:
        add(None, f"This dataset has {len(facts['groups'])} {plural}", text=f"{len(facts['groups'])} {plural}")
    return chips


def _ident(variants, prefixes):
    if len(variants) == 1:
        return variants[0]['identifier']
    ids = [v['identifier'] for v in variants]
    prefix = ids[0]
    for identifier in ids:
        while not identifier.startswith(prefix):
            prefix = prefix[:-1]
    return prefix + '…' if len(prefix) >= 6 else ' '.join(p + '…' for p in prefixes)


def _cells(variants, facts, kind, curated):
    mixed = 0 < sum(1 for v in variants if v['public'] == 'no') < len(variants)
    extra = 'sites' if kind == 'neural' and any(v['sites_text'] for v in variants) else \
        'stimuli' if facts['stimuli_vary'] else None
    for v in variants:
        meta = [f"version {v['version']}"]
        if extra == 'sites' and v['sites_text']:
            meta.append(v['sites_text'])
        if extra == 'stimuli' and v['stimuli'] is not None:
            meta.append(f"{_number(v['stimuli'])} stimuli")
        if curated and not v['has_card']:
            meta.append('no card')
        v['meta'] = ' · '.join(meta)
        v['private'] = mixed and v['public'] == 'no'
        v['title'] = v['identifier'] + (f" — {v['metric_full']}" if v['metric_full'] else '')


def _family(title, kind, variants, group_label, plural):
    curated = any(v['has_record'] for v in variants)
    facts = _facts(variants)
    prefixes = _unique([identifier_prefix(v['identifier']) for v in variants])
    aka = [] if kind == 'engineering' and not curated else \
        [p for p in prefixes if p.lower() not in title.lower()]
    _cells(variants, facts, kind, curated)
    groups = []
    names = _unique([v['group'] or '' for v in variants]) or ['']
    for name in names:
        members = [v for v in variants if (v['group'] or '') == name]
        heading = f'{group_label}: {name} · {len(members)}' if name and len(names) > 1 else None
        groups.append(dict(layout(members), heading=heading))
    panel_facts = [(label, value) for label, value in (
        ('Subjects', fact_text(facts['subjects'])), ('Stimuli', fact_text(facts['stimuli'])),
        ('Visual degrees', fact_text(facts['degrees'])), ('Recording sites', fact_text(facts['sites'])),
        ('Metrics', fact_text(facts['metrics'], ', ')), ('Citation', fact_text(facts['citations'], '; ')))
        if value]
    note = 'No curated metadata.' if not curated else \
        f"{facts['no_card']} of {len(variants)} benchmarks have no card yet." if facts['no_card'] else None
    citations = _words(facts['citations'])
    dois = _unique([v['doi'] for v in variants])
    search = [title, ' '.join(prefixes)] + [' '.join(_words(facts[key])) for key in (
        'citations', 'methods', 'metrics', 'paradigm', 'species', 'regions')] + [v['identifier'] for v in variants]
    n = len(variants)
    return {
        'title': title, 'aka': ', '.join(aka), 'kind': kind, 'kind_label': KIND_LABELS[kind],
        'n': n, 'label': '1 benchmark' if n == 1 else f'{n} benchmarks',
        'button': 'Details' if n == 1 else f'{n} benchmarks',
        'curated': curated,
        # the qualifier is its own part of the line, so that the cut of a long citation keeps it
        'citation': citations[0] + (f' +{len(citations) - 1}' if len(citations) > 1 else '') if citations else '',
        'citation_note': fact_qualifier(facts['citations'], short=True),
        'ident': _ident(variants, prefixes),
        'summary': facts['summary'] and facts['summary']['value'],
        'chips': _chips(kind, facts, plural) if curated else [],
        'facts': panel_facts, 'note': note, 'groups': groups,
        # the paper link of the citation: only when the dataset has one citation and one DOI
        'citation_url': dois[0] if len(dois) == 1 and len(citations) == 1 else None,
        'sample_keys': [v['sample_key'] for v in variants],
        'species': ' '.join(facts['species_tokens']),
        'search': ' '.join(part for part in search if part).lower(),
    }


# The tile slug is also the key of the samples view: one place for its form and its bound.
SLUG_BASE_MAX = 64  # characters of the slugified title; with 'ds-' and a '-<index>' suffix under 80
DATASET_KEY = re.compile(r'ds-[a-z0-9_-]{1,80}')  # the characters of slugify; a slug never passes 80


def dataset_slug(title, index, used):
    """The slug of a dataset tile: ``ds-`` and the slugified title (cut to 64), unique in ``used``."""
    slug = 'ds-' + (slugify(title)[:SLUG_BASE_MAX].strip('-_') or str(index))
    return slug if slug not in used else f'{slug}-{index}'


def build_families(domain, benchmarks, records, parents):
    """The dataset tiles of the shown benchmarks, in the default order.

    ``benchmarks``: the latest instance of each visible type (``id``, ``identifier``,
    ``version``, ``ceiling``). ``records``: the record values by lower score identifier.
    ``parents``: ``identifier -> parent identifier`` of the visible types of the domain.
    """
    families, record_titles = {}, set()
    for benchmark in benchmarks:
        record = records.get(benchmark['identifier'].lower())
        if record:
            title, group = family_key(record['dataset'])
            kind = record['template'] if record['template'] in KIND_ORDER else 'other'
            record_titles.add(title)
            key = ('record', title)
        else:
            kind = kind_of(benchmark['identifier'], parents, domain)
            group = None
            if kind == 'engineering':
                title = engineering_key(benchmark['identifier'], parents, domain)
                key = ('engineering', title)
            else:
                title = identifier_prefix(benchmark['identifier']) or benchmark['identifier']
                key = ('record', title)
        family = families.setdefault(key, {'title': title, 'kind': kind, 'variants': []})
        family['variants'].append(variant(benchmark, record, group))
    out = []
    for (source, title), family in families.items():
        if source == 'engineering':
            short = re.sub(r'-top1$', '', title)
            title = short if short == title or short not in record_titles else f'{short} (top-1)'
        group_label, plural = FAMILY_BASES.get(family['title'], (None, None))
        out.append(_family(title, family['kind'], family['variants'], group_label, plural))
    out.sort(key=lambda f: (KIND_ORDER.index(f['kind']), f['title'].lower()))
    used = set()
    for index, family in enumerate(out):
        family['slug'] = dataset_slug(family['title'], index, used)
        used.add(family['slug'])
    return out


def page_counts(families):
    """Header and pill counts: datasets of each kind, and benchmarks."""
    kinds = {kind: sum(1 for f in families if f['kind'] == kind) for kind in KIND_ORDER}
    # a type pill shows only when the domain has a dataset of that type
    pills = [{'kind': kind, 'label': KIND_LABELS[kind], 'count': kinds[kind]}
             for kind in KIND_ORDER if kinds[kind]]
    return {'datasets': len(families), 'benchmarks': sum(f['n'] for f in families),
            'kinds': kinds, 'pills': pills}


def species_options(families):
    tokens = _unique([token for f in families for token in f['species'].split()])
    tokens.sort(key=lambda s: (s not in SPECIES_ORDER, SPECIES_ORDER.index(s) if s in SPECIES_ORDER else 0, s))
    return [{'value': token, 'label': display_label(token)} for token in tokens]
