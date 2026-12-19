"""The 2022 competition page: a fixed record of the final leaderboard.

The page reads ``benchmarks/data/competition2022.json``, a repository file outside the
static root, and never the database. Each submitter carries only what the page shows: the
public display name and, on a private row, the numeric id that the page shows as
"Anonymous Submitter #<id>" and uses to recognize the owner. The file is validated when it is
loaded; when it cannot be read or has an unexpected structure, the page renders with empty
tables.
"""
import json
import logging
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from django.shortcuts import render

from benchmarks.public_names import public_display_name

logger = logging.getLogger(__name__)

DATA_FILE = Path(settings.BASE_DIR) / 'benchmarks' / 'data' / 'competition2022.json'
TRACKS = ('average_vision', 'V1', 'behavior_vision')
LEADERBOARD_KEYS = ['average', 'V1', 'behavior']
COMPETITION = 'cosyne2022'
SCORE_FIELDS = ['score_raw', 'score_ceiled', 'color']
TOP_KEYS = {'format', 'score_fields', 'domain', 'has_user', 'BASE_DEPTH', 'leaderboard_keys',
            'benchmark_parents', 'uniform_parents', 'not_shown_set', 'comparison_data',
            'stimuli_samples'} | {f'{kind}_{track}' for kind in ('benchmarks', 'models') for track in TRACKS}
BENCHMARK_KEYS = {'identifier', 'short_name', 'version', 'ceiling', 'depth', 'root_parent',
                  'number_of_all_children', 'benchmark_type'}
ROW_KEYS = {'id', 'name', 'reference_identifier', 'public', 'competition', 'rank', 'user', 'scores'}
OPTIONAL_ROW_KEYS = {'num_secondary_models', 'primary_model_id'}


class InvalidData(ValueError):
    """The data file does not have the expected structure. Messages name fields, never values."""


def _require(condition, where):
    if not condition:
        raise InvalidData(f'invalid or missing: {where}')


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_id(value):
    return _is_int(value) and value > 0


def _is_text(value):
    return isinstance(value, str)


def _is_optional_text(value):
    return value is None or isinstance(value, str)


def _is_list_of(value, check):
    return isinstance(value, list) and all(check(item) for item in value)


def _has_keys(value, required, optional=frozenset()):
    return isinstance(value, dict) and required <= set(value) <= (required | optional)


def validate_benchmark(benchmark, where):
    _require(_has_keys(benchmark, BENCHMARK_KEYS), where)
    _require(_is_text(benchmark['identifier']) and _is_text(benchmark['short_name']), where)
    _require(benchmark['version'] is None or _is_int(benchmark['version']), f'{where}.version')
    ceiling = benchmark['ceiling']
    _require(ceiling is None or _is_text(ceiling) or _is_int(ceiling) or isinstance(ceiling, float),
             f'{where}.ceiling')
    _require(_is_int(benchmark['depth']) and _is_int(benchmark['number_of_all_children']), where)
    _require(_is_optional_text(benchmark['root_parent']), f'{where}.root_parent')
    benchmark_type = benchmark['benchmark_type']
    _require(_has_keys(benchmark_type, {'parent', 'reference'}), f'{where}.benchmark_type')
    _require(_is_optional_text(benchmark_type['parent']), f'{where}.benchmark_type.parent')
    reference = benchmark_type['reference']
    _require(reference is None or (_has_keys(reference, {'url'}) and _is_text(reference['url'])),
             f'{where}.benchmark_type.reference')


def validate_row(row, benchmark_count, where):
    _require(_has_keys(row, ROW_KEYS, OPTIONAL_ROW_KEYS), where)
    _require(_is_id(row['id']), f'{where}.id')
    _require(_is_text(row['name']), f'{where}.name')
    _require(_is_optional_text(row['reference_identifier']), f'{where}.reference_identifier')
    _require(isinstance(row['public'], bool), f'{where}.public')
    _require(row['competition'] == COMPETITION, f'{where}.competition')
    _require(_is_int(row['rank']) or row['rank'] == '', f'{where}.rank')
    if 'num_secondary_models' in row:
        _require(_is_int(row['num_secondary_models']) and row['num_secondary_models'] >= 0,
                 f'{where}.num_secondary_models')
    if 'primary_model_id' in row:
        _require(_is_id(row['primary_model_id']), f'{where}.primary_model_id')
    user = row['user']
    _require(_has_keys(user, {'display_name'}, {'id'}), f'{where}.user')
    name = user['display_name']
    _require(name is None or (_is_text(name) and public_display_name(name) == name),
             f'{where}.user.display_name')
    if 'id' in user or not row['public']:
        # get_visibility recognizes the owner of a private row by this id
        _require(_is_id(user.get('id')), f'{where}.user.id')
    scores = row['scores']
    _require(isinstance(scores, list) and len(scores) == benchmark_count, f'{where}.scores')
    for values in scores:
        _require(isinstance(values, list) and len(values) == len(SCORE_FIELDS), f'{where}.scores')
        raw, ceiled, color = values
        _require((_is_int(raw) or isinstance(raw, float) or _is_text(raw)) and _is_text(ceiled) and _is_text(color),
                 f'{where}.scores')


def validate(data):
    """Raise InvalidData unless the parsed file has exactly the structure the page renders."""
    _require(_has_keys(data, TOP_KEYS), 'top-level keys')
    _require(data['format'] == 1 and _is_int(data['format']), 'format')
    _require(data['score_fields'] == SCORE_FIELDS, 'score_fields')
    _require(_is_text(data['domain']), 'domain')
    _require(isinstance(data['has_user'], bool), 'has_user')
    _require(_is_int(data['BASE_DEPTH']), 'BASE_DEPTH')
    _require(data['leaderboard_keys'] == LEADERBOARD_KEYS, 'leaderboard_keys')
    parents = data['benchmark_parents']
    _require(isinstance(parents, dict) and all(_is_text(key) and _is_optional_text(value)
                                               for key, value in parents.items()), 'benchmark_parents')
    _require(_is_list_of(data['uniform_parents'], _is_optional_text), 'uniform_parents')
    _require(_is_list_of(data['not_shown_set'], _is_text), 'not_shown_set')
    comparison_data = data['comparison_data']
    # the base template writes this text into a script element unescaped
    _require(_is_text(comparison_data) and '<' not in comparison_data, 'comparison_data')
    try:
        _require(isinstance(json.loads(comparison_data), list), 'comparison_data')
    except json.JSONDecodeError:
        raise InvalidData('invalid or missing: comparison_data') from None
    _require(_is_list_of(data['stimuli_samples'], lambda sample: _has_keys(
        sample, {'path', 'benchmark_identifier'}) and _is_text(sample['path'])
        and _is_text(sample['benchmark_identifier'])), 'stimuli_samples')
    for track in TRACKS:
        benchmarks = data[f'benchmarks_{track}']
        _require(isinstance(benchmarks, list) and benchmarks, f'benchmarks_{track}')
        for index, benchmark in enumerate(benchmarks):
            validate_benchmark(benchmark, f'benchmarks_{track}[{index}]')
        rows = data[f'models_{track}']
        _require(isinstance(rows, list), f'models_{track}')
        for index, row in enumerate(rows):
            validate_row(row, len(benchmarks), f'models_{track}[{index}]')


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
    """The template context from the parsed data file; InvalidData when its structure is wrong."""
    validate(data)
    context = {
        'leaderboard_keys': data['leaderboard_keys'],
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
            scores = []
            for benchmark, values in zip(benchmarks, row['scores']):
                score = dict(zip(SCORE_FIELDS, values))
                score['benchmark'] = {'short_name': benchmark['short_name'], 'depth': benchmark['depth']}
                score['versioned_benchmark_identifier'] = benchmark['identifier']
                scores.append(score)
            models.append({**row, 'scores': scores})
        context[f'benchmarks_{track}'] = as_records(benchmarks)
        context[f'models_{track}'] = as_records(models)
    return context


@lru_cache(maxsize=1)
def load_context():
    """The validated context of the data file, read once per process (the file changes only
    with a deploy). A file that fails validation is not cached: each request tries again."""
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
    except (OSError, ValueError, KeyError, TypeError, RecursionError):  # RecursionError: deeply nested JSON
        logger.exception('The 2022 competition data file could not be read')
        context = empty_context()
    else:
        try:
            return render(request, 'benchmarks/competition2022.html', context)
        except Exception:  # a validated file renders; this keeps any other defect from a 500
            logger.exception('The 2022 competition page could not be rendered from the data file')
            context = empty_context()
    return render(request, 'benchmarks/competition2022.html', context)
