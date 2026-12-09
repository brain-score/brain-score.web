"""Benchmark card context from one record row and its ``fields`` column (design 7.1, 7.4).

The card reads the record table directly, not the view: the benchmark page has
no page cache, so a published change shows at once.
"""

from django.db.models.functions import Coalesce, Lower

from benchmarks.models import BenchmarkMetadataRecord
from .labels import ACCESS_LABELS, access_label, display_label, path_label, section_label
from .paths import BOOLEAN_PATHS, NUMBER_PATHS, PATH_SETS, TOKEN_PATHS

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
# Shown inside the row of /common/data_public, not as a row of its own.
HIDDEN_PATHS = {'/common/data_access'}


def find_record(domain, identifier):
    """The record that joins a ``BenchmarkType`` identifier, as the view joins it."""
    return (BenchmarkMetadataRecord.objects
            .annotate(score_key=Lower(Coalesce('score_identifier', 'identifier')))
            .filter(domain__iexact=domain, score_key=identifier.lower())
            .first())


def safe_url(url):
    """Only ``https`` links are rendered; metadata text comes from pull requests."""
    return url if isinstance(url, str) and url.lower().startswith('https://') else None


def status_badge(status):
    if not status:
        return None
    return {'status': status, 'label': STATUS_LABELS.get(status, display_label(status))}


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


def _row(path, field):
    row = {'path': path, 'label': path_label(path), 'description': None, 'brainscore': None,
           'tags': [], 'sources': [], 'note': None, 'access': None, 'badge': None}
    if field is None:
        # An absent key is not stated; no assertion of its own, so no badge.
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
    if missing == 'not_applicable':
        row['badge'] = {'status': 'not_applicable', 'label': 'Not applicable'}
    else:
        row['badge'] = status_badge(field.get('status'))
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
        row['access'] = {
            'badge': status_badge(field.get('access_status')),
            'parts': [{'label': label, 'value': access_label(access.get(key))}
                      for key, label in ACCESS_LABELS],
        }
    parts = [name for name, present in (('description', row['description']),
                                         ('curation note', row['note']),
                                         ('sources', row['sources'])) if present]
    row['has_detail'] = bool(parts)
    row['detail_label'] = _sentence_list(parts)
    return row


def build_card(record, instance_version=None):
    """Sections and rows of the card, from the path set of the record's own type only.

    Reads only the stored record and the website tables of ``paths``: this page
    must not import ``brainscore_core``.
    """
    fields = record.fields or {}
    sections = []
    for path in PATH_SETS.get(record.template, ()):
        if path in HIDDEN_PATHS:
            continue
        parts = path.strip('/').split('/')
        section_slug, subsection_slug = parts[0], parts[1] if len(parts) == 3 else None
        if not sections or sections[-1]['slug'] != section_slug:
            sections.append({'slug': section_slug, 'label': section_label(section_slug),
                             'rows': [], 'subsections': []})
        section = sections[-1]
        row = _row(path, fields.get(path))
        if subsection_slug is None:
            section['rows'].append(row)
            continue
        if not section['subsections'] or section['subsections'][-1]['slug'] != subsection_slug:
            section['subsections'].append({'slug': subsection_slug,
                                           'label': section_label(subsection_slug), 'rows': []})
        section['subsections'][-1]['rows'].append(row)

    notice = None
    if record.card_version is not None and instance_version is not None \
            and record.card_version != instance_version:
        notice = (f'This card describes version {record.card_version}. '
                  f'This page shows version {instance_version}.')
    return {
        'identifier': record.identifier,
        'summary': record.summary,
        'dataset': record.dataset,
        'template': display_label(record.template),
        'confidence': ({'status': record.overall_confidence,
                        'label': display_label(record.overall_confidence)}
                       if record.overall_confidence else None),
        'version_notice': notice,
        'sections': sections,
    }


def benchmark_card_context(domain, identifier, instance_version=None):
    """``{'state': 'card' | 'minimum' | 'none', 'card': ..., 'record': ...}`` for the page."""
    record = find_record(domain, identifier)
    if record is None:
        return {'state': 'none', 'card': None, 'record': None}
    if not record.has_card:
        return {'state': 'minimum', 'card': None, 'record': record}
    return {'state': 'card', 'card': build_card(record, instance_version), 'record': record}
