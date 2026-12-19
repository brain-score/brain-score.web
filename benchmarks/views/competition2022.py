"""The 2022 competition page: a fixed record of the final leaderboard.

The page reads ``benchmarks/data/competition2022.json``, a repository file outside the
static root, and never the database. Each submitter carries only what the page shows: the
public display name and, on a private row, the numeric id that the page shows as
"Anonymous Submitter #<id>" and uses to recognize the owner. When the file cannot be read,
the page renders with empty tables.
"""
import json
import logging
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from django.shortcuts import render

logger = logging.getLogger(__name__)

DATA_FILE = Path(settings.BASE_DIR) / 'benchmarks' / 'data' / 'competition2022.json'
TRACKS = ('average_vision', 'V1', 'behavior_vision')
LEADERBOARD_KEYS = ['average', 'V1', 'behavior']


class Record:
    """Attribute access to a JSON object; a missing attribute is None, as the templates expect."""

    def __init__(self, data):
        for key, value in data.items():
            setattr(self, key, as_records(value))

    def __getattr__(self, name):
        if name.startswith('__'):  # protocol lookups such as __html__ stay absent
            raise AttributeError(name)
        return None


def as_records(value):
    if isinstance(value, dict):
        return Record(value)
    if isinstance(value, list):
        return [as_records(item) for item in value]
    return value


def build_context(data):
    """The template context from the parsed data file."""
    score_fields = data['score_fields']
    context = {
        'leaderboard_keys': data.get('leaderboard_keys', LEADERBOARD_KEYS),
        'domain': data['domain'],
        'has_user': data['has_user'],
        'BASE_DEPTH': data['BASE_DEPTH'],
        'benchmark_parents': data['benchmark_parents'],
        'uniform_parents': set(data['uniform_parents']),
        'not_shown_set': set(data['not_shown_set']),
        'comparison_data': data['comparison_data'],
        'stimuli_samples': as_records(data['stimuli_samples']),
    }
    for track in TRACKS:
        benchmarks = data[f'benchmarks_{track}']
        models = []
        for row in data[f'models_{track}']:
            if len(row['scores']) != len(benchmarks):
                raise ValueError(f'{track}: a row has {len(row["scores"])} scores for {len(benchmarks)} benchmarks')
            scores = []
            for benchmark, values in zip(benchmarks, row['scores']):
                score = dict(zip(score_fields, values))
                score['benchmark'] = {'short_name': benchmark['short_name'], 'depth': benchmark['depth']}
                score['versioned_benchmark_identifier'] = benchmark['identifier']
                scores.append(score)
            models.append({**row, 'scores': scores})
        context[f'benchmarks_{track}'] = as_records(benchmarks)
        context[f'models_{track}'] = as_records(models)
    return context


@lru_cache(maxsize=1)
def load_context():
    """The context of the data file, read once per process (the file changes only with a deploy)."""
    with open(DATA_FILE, encoding='utf-8') as handle:
        return build_context(json.load(handle))


def empty_context():
    context = {'leaderboard_keys': LEADERBOARD_KEYS, 'stimuli_samples': []}
    for track in TRACKS:
        context[f'benchmarks_{track}'] = []
        context[f'models_{track}'] = []
    return context


def view(request):
    try:
        context = dict(load_context())
    except (OSError, ValueError, KeyError, TypeError):
        logger.exception('The 2022 competition data file could not be read')
        context = empty_context()
    return render(request, 'benchmarks/competition2022.html', context)
