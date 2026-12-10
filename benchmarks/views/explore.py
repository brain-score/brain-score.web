import re

from django.db.models import F
from django.db.models.fields.json import KeyTextTransform, KeyTransform
from django.db.models.functions import Coalesce, Lower
from django.core.cache import cache
from django.http import Http404, JsonResponse
from django.shortcuts import render

from benchmarks.benchmark_metadata.families import build_families, page_counts, species_options
from benchmarks.models import BenchmarkInstance, BenchmarkMetadataRecord, BenchmarkType, Model
from benchmarks.views.benchmark import sample_stimuli
from ..utils import cache_page_for_anonymous

# The eight values of ``fields`` that the tiles use; the rest of ``fields`` (sources,
# notes, status) stays in the database. Each path is a path of ``paths.PATH_SETS``.
FIELD_VALUES = {
    'metric': '/common/metric_type',
    'modality': '/recording/modality',
    'subjects': '/subjects/number_of_subjects',
    'paradigm': '/experimental_paradigm/paradigm',
    'citation': '/common/citation',
    'doi': '/common/doi',
    'degrees': '/stimulus_presentation/visual_degrees',
    'sites': '/recording/number_of_neurons_or_sites',
}
RECORD_COLUMNS = ('dataset', 'template', 'has_card', 'summary', 'data_public', 'species',
                  'brain_region', 'stimulus_count')


def shown_benchmarks(domain):
    """The benchmarks of today's explore page: the latest instance of each visible type."""
    return list(BenchmarkInstance.objects
                .filter(benchmark_type__domain=domain, benchmark_type__visible=True)
                .order_by('benchmark_type__identifier', '-version')
                .distinct('benchmark_type__identifier')
                .values('id', 'version', 'ceiling', identifier=F('benchmark_type__identifier')))


def shown_records(domain, identifiers):
    """The record values of the shown benchmarks, by lower score identifier (one query).

    A record that joins no shown benchmark is not read. A field counts only when it is stated.
    """
    if not identifiers:
        return {}
    annotations = {}
    for name, path in FIELD_VALUES.items():
        annotations[f'f_{name}'] = KeyTransform('value', KeyTransform(path, 'fields'))
        annotations[f'm_{name}'] = KeyTextTransform('missing', KeyTransform(path, 'fields'))
    annotations['sites_unit'] = KeyTextTransform('unit', KeyTransform(FIELD_VALUES['sites'], 'fields'))
    rows = (BenchmarkMetadataRecord.objects
            .annotate(score_key=Lower(Coalesce('score_identifier', 'identifier')), **annotations)
            .filter(domain__iexact=domain, score_key__in=[i.lower() for i in identifiers])
            .values('score_key', 'sites_unit', *RECORD_COLUMNS, *annotations))
    records = {}
    for row in rows:
        record = {column: row[column] for column in RECORD_COLUMNS}
        for name in FIELD_VALUES:
            stated = (row[f'm_{name}'] or 'stated') == 'stated'
            record[name] = row[f'f_{name}'] if stated else None
        record['sites_unit'] = row['sites_unit']
        records[row['score_key']] = record
    return records


def model_order(name):
    """Case-insensitive natural order: ``resnet-18`` before ``resnet-101``."""
    return [int(part) if part.isdecimal() else part.lower() for part in re.split(r'(\d+)', name)], name


def model_list(query):
    """The models of one list in page order, each with the letter heading it is shown under.

    The one sort of the model lists; the database only filters.
    """
    models = sorted(query.values('name', 'id'), key=lambda model: model_order(model['name']))
    for model in models:
        first = model['name'][:1].upper()
        model['letter'] = first if first.isalpha() else '0–9' if first.isdecimal() else '#'
    return models


def benchmark_context(domain):
    benchmarks = shown_benchmarks(domain)
    records = shown_records(domain, [b['identifier'] for b in benchmarks])
    parents = dict(BenchmarkType.objects.filter(domain=domain, visible=True)
                   .values_list('identifier', 'parent_id'))
    families = build_families(domain, benchmarks, records, parents)
    return {'families': families, 'counts': page_counts(families),
            'species_options': species_options(families)}


@cache_page_for_anonymous(timeout=5 * 60)
def view(request, domain):
    base_query = Model.objects.filter(domain=domain, public=True)

    reference_groups = [
        Model.Group.REFERENCE,
        Model.Group.TOP10_2024,
        Model.Group.BEST_NEURAL,
        Model.Group.BEST_BEHAVIORAL,
        Model.Group.GLOBAL_SCORE,
    ]

    reference_models = model_list(base_query.filter(group__in=reference_groups))
    other_models = model_list(base_query.filter(group__isnull=True))

    total_model_count = base_query.count()

    context = {
        'domain': domain,
        'reference_models': reference_models,
        'other_models': other_models,
        'total_model_count': total_model_count,
        **benchmark_context(domain),
    }
    return render(request, 'benchmarks/explore.html', context)


SAMPLE_CANDIDATES = 40  # benchmarks of one dataset that the sample lookup tries
SAMPLE_SHOWN = 8
DATASET_KEY = re.compile(r'ds-[a-z0-9-]{1,80}')


def _sample_keys(domain):
    """``slug -> versioned identifiers`` of the shown (live) benchmarks of each dataset.

    Kept in the cache for the page's 5 minutes: 0 queries when warm, the 3 benchmark
    queries of the page when cold. Only shown benchmarks are in it, so the samples view
    cannot probe a hidden or retired benchmark.
    """
    cache_key = f'explore-sample-keys:{domain}'
    keys = cache.get(cache_key)
    if keys is None:
        keys = {family['slug']: family['sample_keys'] for family in benchmark_context(domain)['families']}
        cache.set(cache_key, keys, 5 * 60)
    return keys


def samples(request, domain, key):
    """Sample stimulus URLs of one dataset (``key``: the slug of its tile), asked when its panel opens.

    The lookup of the benchmark page (``sample_stimuli``) finds the first benchmark of the
    dataset with a sample (one file check each, at most 40), then lists its first 8 images.
    One cache entry for each (domain, dataset): the query string is not part of the key.
    """
    if not DATASET_KEY.fullmatch(key):
        raise Http404('unknown dataset')
    cache_key = f'explore-samples:{domain}:{key}'
    urls = cache.get(cache_key)
    if urls is None:
        candidates = _sample_keys(domain).get(key)
        if candidates is None:
            raise Http404('unknown dataset')
        urls = next((sample_stimuli(c, count=SAMPLE_SHOWN) for c in candidates[:SAMPLE_CANDIDATES]
                     if sample_stimuli(c, count=1)), [])
        cache.set(cache_key, urls, 60 * 60)
    return JsonResponse({'urls': urls})
