"""Benchmark card context from one record row and its ``fields`` column (design 7.1, 7.4).

The card has the form of the model card: a heading with the summary, the key
facts as an at-a-glance grid, the detailed sections on demand, and a provenance
box with the status counts and the overall confidence (Layout round 1).

The card reads the record table directly, not the view: the benchmark page has
no page cache, so a published change shows at once.
"""

import re

from django.db.models.functions import Coalesce, Lower

from benchmarks.metadata_display import confidence_dot, overall_confidence
from benchmarks.model_metadata.repository import SCHEMA_VERSION
from benchmarks.models import BenchmarkMetadataPublication, BenchmarkMetadataRecord
from .labels import ACCESS_LABELS, access_label, display_label, path_label, section_label
from .labels import key_fact_label
from .paths import DETAILS, HEADER_PATHS, KEY_FACTS, PATH_SETS as DISPLAY_ORDER, TOKEN_PATHS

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
# A description that starts with one of these phrases says only that the value is missing,
# unless it is long (``INFORMATIVE_LENGTH``) or has a second sentence.
MISSING_PHRASES = tuple(text.lower() for text in MISSING_TEXT.values()) + (
    'n/a', 'not available', 'unknown', 'none')
INFORMATIVE_LENGTH = 80
# Words that carry no fact in a parenthesis after a missing-value phrase:
# ``Not stated (computed at runtime)`` beside ``Runtime only`` adds nothing.
SMALL_WORDS = frozenset((
    'a', 'an', 'the', 'of', 'for', 'in', 'on', 'at', 'by', 'to', 'with', 'via', 'from',
    'and', 'or', 'is', 'are', 'not', 'no', 'only', 'computed'))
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
    # Core gives a stated value the type of its kind (benchmarks._check_value), so the JSON type
    # tells a yes/no or a number path; bool comes first, because a bool is also an int.
    if isinstance(value, bool):
        return 'Yes' if value else 'No'
    if path in TOKEN_PATHS and isinstance(value, str):
        return display_label(value)
    if isinstance(value, (int, float)):
        unit = field.get('unit') if path == '/recording/number_of_neurons_or_sites' else UNITS.get(path)
        return _number(value) + (f' {unit}' if unit else '')
    return str(value)


def _fold(text):
    return ' '.join(str(text).split()).casefold() if text is not None else ''


def _bare(text):
    """``text`` without punctuation and spaces: what is left when a repeat is taken out."""
    return re.sub(r'[\W_]+', '', text)


def _words(text):
    return set(re.findall(r'[^\W_]+', text))


def _missing_text_adds_nothing(rest, value, na_text):
    """The rule (a) test for what follows the missing-value phrase.

    ``: more words`` is a fact (``None: no shared images between train and test``).
    ``(words)`` adds nothing only when each word that is not a small word is in the
    shown value or the not-applicable text (``linear`` in ``computed at runtime with
    the linear metric`` is a fact). Any other form keeps the plain rule (a).
    """
    rest = rest.strip()
    if rest.startswith(':') and _bare(rest):
        return False
    parenthesis = re.fullmatch(r'\((.*)\)', rest)
    if parenthesis:
        return _words(parenthesis[1]) - SMALL_WORDS <= _words(_fold(value)) | _words(_fold(na_text))
    return True


def description_adds_nothing(description, value, na_text=None):
    """True when a row description gives no information beyond the row itself.

    After trim and case-fold, a description adds nothing when
    (a) it is a missing-value text: it starts with a phrase of ``MISSING_PHRASES``,
        is at most ``INFORMATIVE_LENGTH`` characters long, has no second sentence, and
        what follows the phrase adds no fact (``_missing_text_adds_nothing``):
        ``Not stated (computed at runtime)`` beside ``Runtime only``; or
    (b) it repeats the shown value or the not-applicable text: it equals it, is contained
        in it, or is nothing but it plus punctuation.
    The card then shows no fold-out for it; the published entry keeps the description.
    """
    text = _fold(description)
    if not _bare(text):
        return True
    for shown in (_fold(value), _fold(na_text)):
        if shown and (text in shown or not _bare(text.replace(shown, ''))):
            return True
    for phrase in MISSING_PHRASES:
        if text.startswith(phrase) and not _bare(text[len(phrase):len(phrase) + 1]):
            short = len(text) <= INFORMATIVE_LENGTH
            one_sentence = not re.search(r'[.;!?]\s+\S', text)
            return short and one_sentence and _missing_text_adds_nothing(
                text[len(phrase):], value, na_text)
    return False


def _source_names(sources):
    """``benchmark_code`` -> ``benchmark code``: the source text of the model card dot."""
    names = [str(source.get('name') or source.get('kind') or '').replace('_', ' ') for source in sources]
    return '; '.join(name for name in names if name) or 'Source not documented'


def _dot(status, sources):
    """The confidence dot of a benchmark card field (``metadata_display.confidence_dot``)."""
    return confidence_dot(status, _source_names(sources or []))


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
           'tags': [], 'access': None, 'status': None,
           'dot': None, 'link': None, 'na_text': None}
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
    row['dot'] = _dot(status, field.get('sources'))
    row['brainscore'] = field.get('brainscore')
    row['tags'] = list(field.get('tags') or [])
    if path == '/common/data_public' and field.get('access'):
        access = field['access']
        access_status = field.get('access_status')
        row['access'] = {
            'status': access_status,
            'dot': _dot(access_status, field.get('sources')),
            'parts': [{'label': label, 'value': access_label(access.get(key))}
                      for key, label in ACCESS_LABELS],
        }
    if row['description'] and description_adds_nothing(row['description'], row['value'], row['na_text']):
        row['description'] = None
    # The sources are in the Sources section of the details dialog, and the curation note
    # stays in the published entry: the card shows the confidence dots, not the notes.
    row['has_detail'] = bool(row['description'])
    row['detail_label'] = 'Description' if row['description'] else ''
    return row


# A citation longer than this folds in the Sources section.
LONG_CITATION = 240


def _card_sources(paths, fields):
    """Each source of the card once, in the order of ``paths``, with the sections that cite it.

    A field with no assertion of its own takes the sources of its section assertion,
    so the same source repeats on many fields; this list names it one time.
    """
    sources = {}
    for path in paths:
        field = fields.get(path)
        if field is None:
            continue
        section = section_label(path.strip('/').split('/')[0])
        for source in field.get('sources') or []:
            name = source.get('name') or source.get('kind')
            if not name:
                continue
            entry = sources.get(name)
            if entry is None:
                citation = source.get('citation')
                if isinstance(citation, str) and citation.strip().lower() == display_label(name).lower():
                    citation = None  # e.g. ``metric_code`` with the citation "Metric code"
                entry = sources[name] = {
                    'name': name,
                    'label': display_label(name),
                    'kind': display_label(source.get('kind')),
                    'citation': citation,
                    'long_citation': isinstance(citation, str) and len(citation) > LONG_CITATION,
                    'url': safe_url(source.get('url')),
                    'unreviewed': source.get('kind') == 'unreviewed',
                    'cited_by': [],
                }
            if section not in entry['cited_by']:
                entry['cited_by'].append(section)
    # Sections in the order in which ``paths`` names them first, present or not.
    rank = {}
    for path in paths:
        rank.setdefault(section_label(path.strip('/').split('/')[0]), len(rank))
    for entry in sources.values():
        entry['cited_by'].sort(key=rank.get)
    return list(sources.values())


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

    # The badge is computed from the documented fields (Rule C), without the overall confidence
    # field itself; the curated ``record.overall_confidence`` stays in the data only.
    rule_counts = dict(counts)
    rule_counts[count_status(fields.get('/common/overall_confidence'))] -= 1
    confidence = overall_confidence(rule_counts['verified'], rule_counts['probable'],
                                    rule_counts['uncertain'])

    sections = _sections(detail_paths, fields)
    # Detail paths first, so that "Cited by" has the section order of the dialog.
    sources = _card_sources(detail_paths + HEADER_PATHS + key_paths, fields)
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
        'overall_confidence': confidence,
        'verification': verification,
        'source': 'curated',
        'version_notice': notice,
        'key_facts': key_facts,
        'sections': sections,
        'sources': sources,
        'details_documented': sum(section['documented'] for section in sections),
        'details_total': sum(section['total'] for section in sections),
    }


# Value keys next to a field key (``x_description`` after ``x``), in this order.
FIELD_KEY_SUFFIXES = ('', '_description', '_unit', '_tags', '_brainscore')


def _ordered(mapping, prefix, order):
    """A mapping with its keys in card order: ``jsonb`` does not keep the order of the file."""
    def rank(key):
        for position, suffix in enumerate(FIELD_KEY_SUFFIXES):
            if suffix and not key.endswith(suffix):
                continue
            base = key[:len(key) - len(suffix)] if suffix else key
            path = f'{prefix}/{base}'
            indexes = [i for i, known in enumerate(order) if known == path or known.startswith(path + '/')]
            if indexes:
                return (0, min(indexes), position)
        return (1, len(order), 0)  # unknown keys, sources and assertions keep their place at the end
    result = {}
    for key in sorted(mapping, key=rank):
        value = mapping[key]
        result[key] = _ordered(value, f'{prefix}/{key}', order) if isinstance(value, dict) \
            and prefix.count('/') < 2 and key not in ('sources', 'data_access') else value
    return result


def published_schema(record):
    """The schema badge and dialog of a record: the schema version and its published entry.

    The entry comes from the stored publication document (the benchmark's mapping in
    the repository ``metadata.yaml``), shown as YAML with the file header; this read path
    uses PyYAML of the website, not ``brainscore_core``.
    """
    import yaml
    publication = (BenchmarkMetadataPublication.objects
                   .filter(domain__iexact=record.domain, identifier__iexact=record.identifier,
                           removed_at__isnull=True)
                   .only('repository', 'path', 'commit_sha', 'pull_request', 'document')
                   .first())
    schema = {'schema_version': SCHEMA_VERSION, 'schema_yaml': None, 'publication': None}
    if publication is None or not isinstance(publication.document, dict):
        return schema
    document = {'schema_version': SCHEMA_VERSION, 'domain': record.domain,
                'benchmarks': {record.identifier: _ordered(
                    publication.document, '', DISPLAY_ORDER.get(record.template, ()))}}
    schema['schema_yaml'] = yaml.safe_dump(document, sort_keys=False, allow_unicode=True, width=72)
    schema['publication'] = {
        'repository': publication.repository,
        'path': publication.path,
        'commit': (publication.commit_sha or '')[:12],
        'pull_request': publication.pull_request or None,
    }
    return schema


def benchmark_card_context(domain, identifier, instance_version=None):
    """``{'state': 'card' | 'minimum' | 'none', 'card': ..., 'record': ...}`` for the page."""
    record = find_record(domain, identifier)
    if record is None:
        return {'state': 'none', 'card': None, 'record': None}
    schema = published_schema(record)
    # The label of the edit entry: "Propose an edit" on a card, "Add metadata" otherwise.
    schema['has_metadata_content'] = bool(record.has_card)
    if not record.has_card:
        return {'state': 'minimum', 'card': None, 'record': record, 'schema': schema}
    return {'state': 'card', 'card': build_card(record, instance_version), 'record': record,
            'schema': schema}
