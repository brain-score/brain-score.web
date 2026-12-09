"""Benchmark card context from one record row and its ``fields`` column (design 7.1, 7.4).

The card has the form of the model card: a heading with the summary, the key
facts as an at-a-glance grid, the detailed sections on demand, and a provenance
box with the status counts and the overall confidence (Layout round 1).

The card reads the record table directly, not the view: the benchmark page has
no page cache, so a published change shows at once.
"""

from django.db.models.functions import Coalesce, Lower

from benchmarks.models import BenchmarkMetadataRecord
from .labels import ACCESS_LABELS, access_label, display_label, path_label, section_label
from .labels import key_fact_label
from .paths import BOOLEAN_PATHS, DETAILS, KEY_FACTS, NUMBER_PATHS, TOKEN_PATHS

STATUS_LABELS = {
    'verified': 'Verified',
    'probable': 'Probable',
    'uncertain': 'Uncertain',
    'undocumented': 'Undocumented',
}
MISSING_TEXT = {
    'not_stated': 'Not stated',
    'not_applicable': 'Not applicable',
    'runtime_only': 'Runtime only',
}
# The fixed unit of a number path (design 2.4); the site count has its own unit key.
UNITS = {
    '/common/stimulus_count': 'stimuli',
    '/subjects/number_of_subjects': 'subjects',
    '/recording/field_strength': 'T',
    '/recording/tr': 's',
    '/stimulus_presentation/visual_degrees': 'degrees',
    '/stimulus_presentation/presentation_duration': 'ms',
}
# The model card counts these statuses; anything else counts as undocumented.
COUNTED_STATUSES = ('verified', 'probable', 'uncertain')


def find_record(domain, identifier):
    """The record that joins a ``BenchmarkType`` identifier, as the view joins it."""
    return (BenchmarkMetadataRecord.objects
            .annotate(score_key=Lower(Coalesce('score_identifier', 'identifier')))
            .filter(domain__iexact=domain, score_key=identifier.lower())
            .first())


def safe_url(url):
    """Only ``https`` links are rendered; metadata text comes from pull requests."""
    return url if isinstance(url, str) and url.lower().startswith('https://') else None


def _number(value):
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, int):
        return f'{value:,}'
    return f'{value:g}'


def _display(path, field):
    """The visible value of a stated field."""
    value = field.get('value')
    if value is None:
        # A null number with a description is a stated value: the description is the value.
        return field.get('description')
    if path in BOOLEAN_PATHS:
        return 'Yes' if value else 'No'
    if path in TOKEN_PATHS and isinstance(value, str):
        return display_label(value)
    if path in NUMBER_PATHS and isinstance(value, (int, float)) and not isinstance(value, bool):
        unit = field.get('unit') if path == '/recording/number_of_neurons_or_sites' else UNITS.get(path)
        return _number(value) + (f' {unit}' if unit else '')
    return str(value)


def _sentence_list(words):
    """``['description', 'sources']`` -> ``Description and sources``."""
    if not words:
        return ''
    text = words[0] if len(words) == 1 else ', '.join(words[:-1]) + ' and ' + words[-1]
    return text[:1].upper() + text[1:]


def _source_names(sources):
    """``benchmark_code`` -> ``benchmark code``: the source text of the model card dot."""
    names = [str(source.get('name') or source.get('kind') or '').replace('_', ' ') for source in sources]
    return '; '.join(name for name in names if name) or 'Source not documented'


def _dot(status, sources):
    """The model card confidence dot: only probable and uncertain values have one."""
    if status not in ('probable', 'uncertain'):
        return None
    return {'status': status, 'source': _source_names(sources or [])}


def doi_url(value):
    """A link for a DOI value: ``10.x/y`` or an ``https`` URL."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if value.lower().startswith('10.'):
        return 'https://doi.org/' + value
    return safe_url(value)


def count_status(field):
    """The status that a field adds to the provenance counts."""
    if field is None or (field.get('missing') or 'stated') == 'not_stated':
        return 'undocumented'
    status = field.get('status')
    return status if status in COUNTED_STATUSES else 'undocumented'


def _row(path, field, label=None):
    row = {'path': path, 'label': label or path_label(path), 'description': None, 'brainscore': None,
           'tags': [], 'sources': [], 'note': None, 'access': None, 'status': None,
           'status_label': None, 'dot': None, 'link': None, 'na_text': None}
    if field is None:
        # An absent key is not stated; no assertion of its own, so no status.
        row.update(missing='not_stated', value=MISSING_TEXT['not_stated'], has_detail=False)
        return row
    missing = field.get('missing') or 'stated'
    row['missing'] = missing
    if missing == 'stated':
        row['value'] = _display(path, field)
        if field.get('value') is not None:
            row['description'] = field.get('description')
    else:
        value = field.get('value')
        row['value'] = value if isinstance(value, str) else MISSING_TEXT[missing]
        row['description'] = field.get('description')
    if missing == 'not_applicable' and row['value'] != MISSING_TEXT['not_applicable']:
        row['na_text'] = row['value']  # the curated text, e.g. ``N/A (electrophysiology)``
    status = field.get('status')
    if status:
        row['status'] = status
        row['status_label'] = STATUS_LABELS.get(status, display_label(status))
    row['dot'] = _dot(status, field.get('sources'))
    row['brainscore'] = field.get('brainscore')
    row['tags'] = list(field.get('tags') or [])
    row['note'] = field.get('note')
    row['sources'] = [{
        'name': source.get('name'),
        'kind': source.get('kind'),
        'citation': source.get('citation'),
        'url': safe_url(source.get('url')),
        'unreviewed': source.get('kind') == 'unreviewed',
    } for source in field.get('sources') or []]
    if path == '/common/data_public' and field.get('access'):
        access = field['access']
        access_status = field.get('access_status')
        row['access'] = {
            'status': access_status,
            'status_label': STATUS_LABELS.get(access_status, display_label(access_status)),
            'dot': _dot(access_status, field.get('sources')),
            'parts': [{'label': label, 'value': access_label(access.get(key))}
                      for key, label in ACCESS_LABELS],
        }
    parts = [name for name, present in (('description', row['description']),
                                         ('curation note', row['note']),
                                         ('sources', row['sources'])) if present]
    row['has_detail'] = bool(parts)
    row['detail_label'] = _sentence_list(parts)
    return row


def _sections(paths, fields):
    """Consecutive paths of one top-level part make one section; three-part paths a subsection."""
    sections = []
    for path in paths:
        parts = path.strip('/').split('/')
        section_slug, subsection_slug = parts[0], parts[1] if len(parts) == 3 else None
        if not sections or sections[-1]['slug'] != section_slug:
            sections.append({'slug': section_slug, 'label': section_label(section_slug),
                             'rows': [], 'subsections': [], 'documented': 0, 'total': 0})
        section = sections[-1]
        row = _row(path, fields.get(path))
        section['total'] += 1
        section['documented'] += row['missing'] != 'not_stated'
        if subsection_slug is None:
            section['rows'].append(row)
            continue
        if not section['subsections'] or section['subsections'][-1]['slug'] != subsection_slug:
            section['subsections'].append({'slug': subsection_slug,
                                           'label': section_label(subsection_slug), 'rows': []})
        section['subsections'][-1]['rows'].append(row)
    return sections


def build_card(record, instance_version=None):
    """Heading, key facts, sections and provenance, from the path set of the record's own type only.

    Reads only the stored record and the website tables of ``paths``: this page
    must not import ``brainscore_core``.
    """
    fields = record.fields or {}
    key_paths = KEY_FACTS.get(record.template, ())
    detail_paths = DETAILS.get(record.template, ())

    key_facts = []
    for path in key_paths:
        row = _row(path, fields.get(path), key_fact_label(path))
        if path == '/common/citation':
            doi = fields.get('/common/doi') or {}
            if (doi.get('missing') or 'stated') == 'stated' and doi_url(doi.get('value')):
                row['link'] = {'url': doi_url(doi.get('value')), 'label': 'DOI ' + doi['value']}
        key_facts.append(row)

    summary_field = fields.get('/common/summary') or {}
    summary_stated = (summary_field.get('missing') or 'stated') == 'stated'
    summary = {
        'headline': (summary_field.get('value') if summary_stated else None) or record.summary or None,
        'paragraph': summary_field.get('description') if summary_stated else None,
        'dot': _dot(summary_field.get('status'), summary_field.get('sources')),
    }

    # Provenance: every path of the type counts once; data access is part of public data.
    counts = {'verified': 0, 'probable': 0, 'uncertain': 0, 'undocumented': 0}
    for path in ('/common/summary', '/common/overall_confidence', '/common/doi') + key_paths + detail_paths:
        counts[count_status(fields.get(path))] += 1
    total = sum(counts.values())
    verification = dict(counts, total=total, documented=total - counts['undocumented'])

    confidence_field = fields.get('/common/overall_confidence') or {}
    confidence = None
    if record.overall_confidence:
        confidence = {'status': record.overall_confidence,
                      'label': display_label(record.overall_confidence),
                      'note': confidence_field.get('note'),
                      'dot': _dot(confidence_field.get('status'), confidence_field.get('sources'))}

    notice = None
    if record.card_version is not None and instance_version is not None \
            and record.card_version != instance_version:
        notice = (f'This card describes version {record.card_version}. '
                  f'This page shows version {instance_version}.')
    return {
        'identifier': record.identifier,
        'summary': summary,
        'dataset': record.dataset,
        'template': display_label(record.template),
        'confidence': confidence,
        'overall_confidence': confidence,
        'verification': verification,
        'source': 'curated',
        'version_notice': notice,
        'key_facts': key_facts,
        'sections': _sections(detail_paths, fields),
    }


def benchmark_card_context(domain, identifier, instance_version=None):
    """``{'state': 'card' | 'minimum' | 'none', 'card': ..., 'record': ...}`` for the page."""
    record = find_record(domain, identifier)
    if record is None:
        return {'state': 'none', 'card': None, 'record': None}
    if not record.has_card:
        return {'state': 'minimum', 'card': None, 'record': record}
    return {'state': 'card', 'card': build_card(record, instance_version), 'record': record}
