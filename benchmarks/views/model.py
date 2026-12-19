import logging
import threading
from decimal import Decimal, ROUND_HALF_UP
from functools import wraps
import numpy as np
from django.http import Http404
from django.db.models import CharField, F, IntegerField, Value
from django.shortcuts import render
from django.template.defaulttags import register
from django.views.decorators.cache import cache_page
from django.views.decorators.gzip import gzip_page

from .index import get_context, display_model, display_submitter, get_visibility
from .leaderboard import get_ag_grid_context
from .model_trends import load_and_build_score_trend, load_and_build_rank_trend
from .. import benchmark_changes  # noqa: F401 -- registers the version-change template filters
from ..badges import badges_for_model_page
from ..benchmark_metadata.filters import model_page_meta
from ..models import FinalModelContext, Model, ModelMetadataRelationship
from ..model_metadata import repository as metadata_repository
from ..model_metadata.name_architecture import architecture_for_name
from ..public_names import public_display_name
from time import time
_logger = logging.getLogger(__name__)

# Thread-local storage for benchmark lookup (used by template filters)
_thread_locals = threading.local()

# Precomputed color arrays matching JavaScript client-side logic
REDGREEN_COLORS = [
    '#ff0000', '#ff0000', '#ff0000', '#ff0000', '#fe0600', '#fe0600', '#fd0d01', '#fd0d01', '#fc1301', '#fb1901',
    '#fb1901', '#fa1f02', '#f92502', '#f92502', '#f82b02', '#f73103', '#f73103', '#f63703', '#f53d03', '#f44204',
    '#f44204', '#f44804', '#f34d04', '#f25305', '#f15805', '#f15805', '#f05e05', '#ef6306', '#ee6806', '#ed6e06',
    '#ec7307', '#eb7807', '#ea7d07', '#e98208', '#e88708', '#e88708', '#e78c08', '#e69109', '#e69509', '#e59a09',
    '#e49f0a', '#e3a30a', '#e2a80a', '#e1ac0a', '#e0b10b', '#dfb50b', '#deb90b', '#ddbe0c', '#dcc20c', '#dcc60c',
    '#dbca0d', '#d9d20d', '#d8d60d', '#d4d70e', '#cfd60e', '#c9d50e', '#c4d40f', '#bed40f', '#b9d30f', '#b4d20f',
    '#aed110', '#a4cf10', '#9fce10', '#9acd11', '#95cc11', '#90cc11', '#8bcb11', '#86ca12', '#7dc812', '#78c712',
    '#74c613', '#6fc613', '#6ac513', '#66c413', '#5dc214', '#59c114', '#55c014', '#51c015', '#48be15', '#44bd15',
    '#40bc16', '#3cbb16', '#38bb16', '#31b917', '#2db817', '#29b717', '#26b617', '#1eb518', '#1bb418', '#18b319',
    '#18b21c', '#19b124', '#19b028', '#19af2b', '#19ad32', '#1aad36', '#1aac39', '#1aaa40', '#1aa943', '#1ba947',
    '#1ba84a'
]

GRAY_COLORS = [
    '#f2f2f2', '#f2f2f2', '#f2f2f2', '#f2f2f2', '#f0f0f0', '#f0f0f0', '#eeeeee', '#eeeeee', '#ededed', '#ebebeb',
    '#ebebeb', '#e9e9e9', '#e7e7e7', '#e7e7e7', '#e6e6e6', '#e4e4e4', '#e4e4e4', '#e2e2e2', '#e0e0e0', '#dedede',
    '#dedede', '#dddddd', '#dbdbdb', '#d9d9d9', '#d7d7d7', '#d7d7d7', '#d6d6d6', '#d4d4d4', '#d2d2d2', '#d0d0d0',
    '#cecece', '#cdcdcd', '#cbcbcb', '#c9c9c9', '#c7c7c7', '#c7c7c7', '#c5c5c5', '#c4c4c4', '#c2c2c2', '#c0c0c0',
    '#bebebe', '#bdbdbd', '#bbbbbb', '#b9b9b9', '#b7b7b7', '#b5b5b5', '#b4b4b4', '#b2b2b2', '#b0b0b0', '#aeaeae',
    '#adadad', '#a9a9a9', '#a7a7a7', '#a5a5a5', '#a4a4a4', '#a2a2a2', '#a0a0a0', '#9e9e9e', '#9d9d9d', '#9b9b9b',
    '#999999', '#959595', '#949494', '#929292', '#909090', '#8e8e8e', '#8d8d8d', '#8b8b8b', '#878787', '#858585',
    '#848484', '#828282', '#808080', '#7e7e7e', '#7b7b7b', '#797979', '#777777', '#757575', '#727272', '#707070',
    '#6e6e6e', '#6c6c6c', '#6b6b6b', '#676767', '#656565', '#646464', '#626262', '#5e5e5e', '#5c5c5c', '#5b5b5b',
    '#595959', '#555555', '#545454', '#525252', '#4e4e4e', '#4c4c4c', '#4b4b4b', '#474747', '#454545', '#444444',
    '#424242'
]

COLOR_NONE = '#e0e1e2'
GAMMA = 0.5

# Aggregate-root benchmarks rank against ``_rank_models``'s policy (ROUND_HALF_UP
# @ 2 decimals) rather than full-precision floats, so the model card's rank for
# these matches what the leaderboard shows for the same model. Leaf benchmark
# ranks keep full precision -- ties at 3 decimals are rare and the extra detail
# is useful per-benchmark. Vision-only intentionally; add other domains here as
# they get rank-consistency fixes.
_AGG_ROOT_BENCHMARK_IDS = frozenset({
    'average_vision_v0', 'neural_vision_v0',
    'behavior_vision_v0', 'engineering_vision_v0',
})


def _round_half_up_2dp(x):
    return float(Decimal(str(x)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def enrich_model_scores_with_benchmarks(model, benchmarks):
    """
    Enrich model scores with full benchmark metadata.

    After optimization, the materialized view only stores benchmark_type_id in scores.
    This function adds back the full benchmark object with metadata for the model detail page.

    Args:
        model: Model object with scores
        benchmarks: List of FinalBenchmarkContext objects from get_context
    """
    if not hasattr(model, 'scores') or not model.scores:
        return

    # Create benchmark lookup by benchmark_type_id
    benchmark_lookup = {bench.benchmark_type_id: bench for bench in benchmarks}

    # Enrich each score with full benchmark object
    for score in model.scores:
        if not isinstance(score, dict):
            continue

        benchmark_type_id = score.get('benchmark_type_id')
        if not benchmark_type_id or benchmark_type_id not in benchmark_lookup:
            continue

        bench = benchmark_lookup[benchmark_type_id]

        # Create benchmark dict with all fields needed by template
        benchmark_dict = {
            'benchmark_type_id': bench.benchmark_type_id,
            'identifier': bench.identifier,
            'short_name': bench.short_name,
            'version': bench.version,
            'depth': bench.depth,
            'parent': bench.parent,
            'children': bench.children,
            'root_parent': bench.root_parent,
            'ceiling': bench.ceiling,
            'ceiling_error': bench.ceiling_error,
            'url': bench.benchmark_url,
            'bibtex': bench.benchmark_bibtex,
            'number_of_all_children': bench.number_of_all_children,
        }

        # v2 benchmark metadata record, if one joins (design 7.3)
        benchmark_dict['meta'] = model_page_meta(getattr(bench, 'benchmark_metadata', None))

        # Add benchmark object to score
        score['benchmark'] = benchmark_dict


def compute_score_statistics(model, public_models):
    """
    Compute color, best, and median statistics for model scores.

    These fields were removed from the materialized view during optimization
    but are needed for the model detail page visualizations.

    Replicates JavaScript client-side logic from color-utils.js

    Args:
        model: Model object with enriched scores
        public_models: List of all public models to compute statistics against
    """
    if not hasattr(model, 'scores') or not model.scores:
        return

    # Collect scores by benchmark for computing best/median/min/max
    benchmark_scores = {}
    for other_model in public_models:
        if not hasattr(other_model, 'scores') or not other_model.scores:
            continue
        for other_score in other_model.scores:
            if not isinstance(other_score, dict):
                continue
            benchmark_id = other_score.get('benchmark_type_id')
            if not benchmark_id:
                continue
            score_value = other_score.get('score_ceiled')
            if score_value in ('', 'X', None):
                continue
            try:
                score_float = float(score_value)
                if benchmark_id not in benchmark_scores:
                    benchmark_scores[benchmark_id] = []
                benchmark_scores[benchmark_id].append(score_float)
            except (ValueError, TypeError):
                continue

    # Compute statistics for each score
    for score in model.scores:
        if not isinstance(score, dict):
            continue

        benchmark_id = score.get('benchmark_type_id')
        if not benchmark_id:
            continue

        score_value = score.get('score_ceiled')

        # Compute color using same logic as JavaScript client-side
        if score_value not in ('', 'X', None):
            try:
                score_float = float(score_value)
                all_scores = benchmark_scores.get(benchmark_id, [])
                if all_scores:
                    min_score = min(all_scores)
                    max_score = max(all_scores)

                    # Determine if this is an engineering benchmark
                    root_parent = score.get('benchmark', {}).get('root_parent', '')
                    is_engineering = 'engineering' in root_parent.lower() if root_parent else False

                    # Calculate color using JavaScript logic (returns rgba string)
                    color_rgba = calculate_representative_color(
                        score_float, min_score, max_score, is_engineering
                    )
                    score['color'] = f'background-color: {color_rgba}'
                else:
                    score['color'] = f'background-color: {COLOR_NONE}'
            except (ValueError, TypeError):
                score['color'] = f'background-color: {COLOR_NONE}'
        else:
            score['color'] = f'background-color: {COLOR_NONE}'

        # Compute best and median from all public model scores
        all_scores = benchmark_scores.get(benchmark_id, [])
        if all_scores:
            score['best'] = max(all_scores)
            score['median'] = np.median(all_scores)
        else:
            score['best'] = 0
            score['median'] = 0


def calculate_representative_color(value, min_value, max_value, is_engineering):
    """
    Calculate representative color for a score value.
    Replicates the JavaScript calculateRepresentativeColor function.

    Args:
        value: The score value
        min_value: Minimum value in the distribution
        max_value: Maximum value in the distribution
        is_engineering: Whether this is an engineering benchmark (uses grayscale)

    Returns:
        CSS color string with RGBA (e.g., 'rgba(255, 0, 0, 0.85)')
    """
    # Normalize the input value between 0 and 1
    if max_value - min_value == 0:
        normalized_value = 0.5
    else:
        normalized_value = (value - min_value) / (max_value - min_value)
    normalized_value = max(0.0, min(1.0, normalized_value))

    # Apply gamma correction to emphasize differences at the top-end
    normalized_value = normalized_value ** (1.0 / GAMMA)

    # Scale down the normalized value (0.8 factor)
    normalized_value = 0.8 * normalized_value
    normalized_value = max(0.0, min(1.0, normalized_value))

    # Get color array index (0-100)
    idx = int(100 * normalized_value)
    if idx > 100:
        idx = 100

    # Determine color palette based on benchmark type
    color_hex = GRAY_COLORS[idx] if is_engineering else REDGREEN_COLORS[idx]

    # Extract RGB values from hex color
    r = int(color_hex[1:3], 16)
    g = int(color_hex[3:5], 16)
    b = int(color_hex[5:7], 16)

    # Calculate alpha based on value position
    # Linear interpolation: alpha ranges from 0.1 (at min) to 1.0 (at max)
    if max_value - min_value == 0:
        alpha = 1.0
    else:
        slope = -0.9 / (min_value - max_value)
        intercept = 0.1 - slope * min_value
        alpha = slope * value + intercept
    alpha = max(0.0, min(1.0, alpha))

    # Return RGBA color string
    return f'rgba({r}, {g}, {b}, {alpha:.2f})'


def _format_metadata_count(value):
    try:
        value = int(value)
    except (TypeError, ValueError):
        return None
    if value >= 1_000_000_000:
        return f'{value / 1_000_000_000:.1f}'.rstrip('0').rstrip('.') + 'B'
    if value >= 1_000_000:
        return f'{value / 1_000_000:.1f}'.rstrip('0').rstrip('.') + 'M'
    if value >= 1_000:
        return f'{value / 1_000:.1f}'.rstrip('0').rstrip('.') + 'K'
    return str(value)


def _public_models_and_first_parents(domain):
    """Public models of ``domain`` and the recorded first parents, in one query.

    Returns ``([(name, model_id)], {lower identifier: (base_identifier, base_name)})``.
    """
    null_text, null_id = Value(None, output_field=CharField()), Value(None, output_field=IntegerField())
    public = FinalModelContext.objects.filter(domain=domain, public=True).annotate(
        row_name=F('name'), row_id=F('model_id'), row_base_identifier=null_text,
        row_base_name=null_text).values_list('row_name', 'row_id', 'row_base_identifier', 'row_base_name')
    parents = ModelMetadataRelationship.objects.filter(record__domain__iexact=domain, ordinal=0).annotate(
        row_name=F('record__identifier'), row_id=null_id, row_base_identifier=F('base_identifier'),
        row_base_name=F('base_name')).values_list('row_name', 'row_id', 'row_base_identifier', 'row_base_name')
    public_models, first_parents = [], {}
    for name, model_id, base_identifier, base_name in public.union(parents, all=True):
        if model_id is None:
            first_parents[name.lower()] = (base_identifier, base_name)
        else:
            public_models.append((name, model_id))
    return public_models, first_parents


def _same_architecture(name, domain):
    """Name-derived architecture group for a model without a record, or ``None``.

    One query, only for a name that gives an architecture key.
    """
    if architecture_for_name(name, domain) is None:
        return None
    try:
        public_models, first_parents = _public_models_and_first_parents(domain)
    except Exception:  # the group is optional; the page renders without it
        _logger.exception("Could not read public models for the same-architecture list")
        return None
    return metadata_repository.same_architecture(name, domain, public_models, first_parents)


def _account(model):
    """``(id, email)`` of the model's account from the value the view already has;
    the email is only compared, never returned to a template."""
    owner = getattr(model, 'user', None)
    if isinstance(owner, dict):
        return owner.get('id'), owner.get('email')
    return getattr(owner, 'id', None), getattr(owner, 'email', None)


def submitter_label(model, user):
    """The "Contributed by" name of the model page under the name rule
    (benchmarks/public_names.py), compared with the account email; ``None`` when
    no name may be shown."""
    return public_display_name(display_submitter(model, user), _account(model)[1])


def submitter_badges(model, user, label):
    """Badges beside the "Contributed by" name. An empty list when ``label``
    (``submitter_label``) shows no name, or when the model is not public now: the
    check reads ``Model.public`` live (``badges_for_model_page``), not the
    ``public`` flag of the materialized view, which a visibility change does not
    refresh."""
    if label is None:
        return []
    model_id = getattr(model, 'model_id', None) or getattr(model, 'id', None)
    return badges_for_model_page(_account(model)[0], model_id)


def build_model_card_metadata(model, domain='vision'):
    """Assemble the model-card metadata context.

    Curated database records take precedence; models without a record use their
    submission metadata. Database failures must remain visible to monitoring.
    A model with no recorded parent also gets the "Same architecture" list, from
    its name: no more query for a model with a record, one for a model without.
    """
    name = getattr(model, 'name', None)
    result = metadata_repository.get_model_card_metadata(domain, name)
    if result is None:
        metadata = _legacy_model_card_metadata(model)
        metadata['lineage']['same_architecture'] = _same_architecture(name, domain)
        return metadata
    catalog_entry, site = result
    lineage = catalog_entry['lineage']
    same_architecture = None
    if site is not None and not site['has_recorded_parent']:  # a hidden private parent still counts
        same_architecture = metadata_repository.same_architecture(
            name, domain, site['public_models'], site['first_parents'],
            exclude={related['identifier'].lower() for related in lineage['related_models']})
    metadata = metadata_repository.finalize_card_context(
        metadata_repository.with_model_card_ids(catalog_entry, lineage.pop('model_card_ids')),
        'database')
    metadata['lineage']['same_architecture'] = same_architecture
    return metadata


def _legacy_model_card_metadata(model):
    """Fallback for models not yet in the metadata catalog: fill what we can
    from the legacy ``model_meta`` JSON and leave the rest "Not documented"."""
    meta = getattr(model, 'model_meta', None) or {}
    if not isinstance(meta, dict):
        meta = {}

    architecture = meta.get('architecture')
    family = meta.get('model_family')
    if architecture and family and family.lower() not in architecture.lower():
        architecture_description = f'{architecture} ({family})'
    else:
        architecture_description = architecture or family

    parameter_count_display = _format_metadata_count(meta.get('total_parameter_count'))
    if parameter_count_display:
        # legacy table has no exactness flag; counts are typically rounded
        parameter_count_display = f'≈{parameter_count_display}'

    trainable_layers_display = None
    if meta.get('trainable_layers') is not None:
        total = meta.get('total_layers')
        trainable_layers_display = (
            f"{meta['trainable_layers']} of {total} layers" if total
            else f"{meta['trainable_layers']} layers")

    datasets = []
    if meta.get('training_dataset'):
        datasets.append({
            'role_display': 'Training',
            'dataset_name': meta['training_dataset'],
            'sample_count_display': None,
        })

    metadata = {
        'schema_version': '2.0',
        'architecture_description': architecture_description,
        'parameter_count_display': parameter_count_display,
        'input_resolution_display': None,
        'recurrent_display': None,
        'supervision_description': None,
        'weights_provider': 'Hugging Face Hub' if meta.get('hugging_face_link') else None,
        'weights_provider_url': meta.get('hugging_face_link'),
        'trainable_layers_display': trainable_layers_display,
        'checkpoint': None,
        'training_process': None,
        'objective': None,
        'loss': None,
        'learning_rate': None,
        'batch_size': None,
        'preprocessing_description': None,
        'datasets': datasets,
        'contributors': {},
        'license': None,
        'license_nuance': None,
        'intended_use': {
            'applications': [meta['task_specialization']] if meta.get('task_specialization') else [],
            'users': [],
            'limitations': [],
            'biases': [],
        },
        'eval_io': {
            'test_datasets': None,
            'validation_datasets': None,
            'input_format': None,
            'output_format': None,
            'tokenizer': None,
            'model_version': None,
        },
        'lineage': {
            'ancestors': [],
            'current': None,
            'related_models': [],
            'hidden_related_count': 0,
            'has_relationships': False,
        },
        'extra_notes': meta.get('extra_notes'),
    }

    metadata['has_card_content'] = any(metadata[field] for field in
                                       metadata_repository.CARD_CONTENT_FIELDS) \
        or bool(metadata['datasets'] or metadata['contributors']
                or any(metadata['intended_use'].values()))
    # verification counts + field badges come from finalize_card_context
    return metadata_repository.finalize_card_context(metadata, 'legacy')


_LIVE_STATE_ATTR = '_model_page_live_state'
MODEL_NOT_FOUND = "Model not found"

# The two answers of ``model_page_access`` for a page that may be shown.
MODEL_PAGE_PUBLIC = 'public'
MODEL_PAGE_PRIVATE_WITH_RIGHTS = 'private_with_rights'

# Cache-Control of every model page response: a browser or a downstream cache must ask the
# server again before it reuses the page, so a page of a model that was public is not shown
# from such a cache after the model becomes private. The server-side page cache stays.
MODEL_PAGE_CACHE_CONTROL = 'private, no-cache, max-age=0, must-revalidate'


def model_live_state(model_id):
    """``(public, owner_id, submitter_id)`` of the model as it is now: one query by primary key
    (the submitter through a left join). ``(False, None, None)`` when the model row does not
    exist. The ``public`` flag of ``FinalModelContext`` changes only at the next refresh of
    the materialized view, so it cannot decide who may see a model page."""
    row = (Model.objects.filter(pk=model_id)
           .values_list('public', 'owner_id', 'submission__submitter_id').first())
    return (bool(row[0]), row[1], row[2]) if row else (False, None, None)


def model_page_access(live_state, user):
    """The one access decision of the model page, from ``model_live_state`` and the signed-in
    user (``None`` for an anonymous visitor).

    ``MODEL_PAGE_PUBLIC`` for a model that is public now. ``MODEL_PAGE_PRIVATE_WITH_RIGHTS``
    for a private model and its owner, its submitter or a superuser. ``None`` for every other
    visitor: the page then answers exactly as for an unknown model id (``Http404``), so it does
    not show that the model exists."""
    public, owner_id, submitter_id = live_state
    if public:
        return MODEL_PAGE_PUBLIC
    if user is not None and (user.is_superuser or user.id in (owner_id, submitter_id)):
        return MODEL_PAGE_PRIVATE_WITH_RIGHTS
    return None


def _has_model_rights(model, user, live_state):
    """Owner, submitter (now or in the view row) or superuser: who sees the submission
    details and the curated metadata of a private model."""
    if user is None:
        return False
    ids = {live_state[1], live_state[2]}
    for account in (getattr(model, 'user', None), getattr(model, 'submitter', None)):
        ids.add(account.get('id') if isinstance(account, dict) else getattr(account, 'id', None))
    ids.discard(None)
    return bool(user.is_superuser or user.id in ids)


def cache_page_for_anonymous_if_public_now(timeout):
    """Access decision first, then the anonymous page cache of
    ``utils.cache_page_for_anonymous``.

    ``model_page_access`` runs before the cache lookup and before any context is built: a
    visitor without rights to a model that is private now gets ``Http404`` from here, the
    same response as for an unknown id. So the anonymous cache serves only models that are
    public now, and a page cached while the model was public is never served after it becomes
    private. The decision reads the database only, so a cache (Redis) failure cannot show a
    private model; production Redis runs with IGNORE_EXCEPTIONS, so a failure is a cache miss
    and the page still renders. Signed-in users always get a fresh render. The live state is
    kept on the request, so the view does not query it again. Every page leaves with
    ``MODEL_PAGE_CACHE_CONTROL``."""
    def decorator(view_func):
        cached_view = cache_page(timeout)(gzip_page(view_func))

        @wraps(view_func)
        def wrapper(request, id: int, domain: str):
            live_state = model_live_state(id)
            user = request.user if request.user.is_authenticated else None
            access = model_page_access(live_state, user)
            if access is None:
                raise Http404(MODEL_NOT_FOUND)
            setattr(request, _LIVE_STATE_ATTR, live_state)
            if user is None:
                response = cached_view(request, id=id, domain=domain)
            else:
                response = view_func(request, id=id, domain=domain)
            # Set outside cache_page: inside it, "private" or max-age=0 would stop the
            # server-side cache. A response from that cache gets the header here too.
            response['Cache-Control'] = MODEL_PAGE_CACHE_CONTROL
            if response.has_header('Expires'):
                del response['Expires']
            return response
        return wrapper
    return decorator


# Short TTL: model-card metadata syncs every 5 min without bumping the cache version.
@cache_page_for_anonymous_if_public_now(timeout=5 * 60)
def view(request, id: int, domain: str):
    start_time = time()
    # Check if user is logged in
    user = request.user if request.user.is_authenticated else None
    live_state = getattr(request, _LIVE_STATE_ATTR, None)
    if live_state is None:  # called without the decorator
        live_state = model_live_state(id)
    if model_page_access(live_state, user) is None:
        raise Http404(MODEL_NOT_FOUND)
    public_now = live_state[0]

    # Try to get model object
    try:
        model_obj = FinalModelContext.objects.get(model_id=id, domain=domain)
        if model_obj.public and not public_now:
            # The view still says public, but the model is private now (only a visitor with
            # rights gets here): give the page of a private model. This row is fresh from the
            # database; the cached context rows stay as they are. A model that is public now
            # but private in the view keeps the private page until the next refresh.
            model_obj.public = False

        # Get context for model cards - always use global public context for consistent ranking
        context = get_context(user=None, domain=domain, show_public=True)
        # The public models are now cached within the user context
        public_models = context.get('public_models', context['models']) if user else context['models']
        # Determine if submission details should be visible (in most/possible all cases, owner == submitter, and therefore, this can be condensed)
        submission_details_visible = _has_model_rights(model_obj, user, live_state)
        # Get the visibility level for this model
        visibility = get_visibility(model_obj, user)
        # Try to find the model in the context
        # Only a model that is public now may use its row of the public context
        filtered_models = [model for model in context['models'] if model.model_id == id] \
            if model_obj.public else []

        # The below is used to make use of get_context caching and provides a fallback in case returned cache is missing data
        if filtered_models:
            # Found in context, use this for complete data
            model = filtered_models[0]
        else:
            # Not found in context, use the database object
            model = model_obj

        # Enrich scores with full benchmark metadata for model detail page
        # (Materialized view optimization removed benchmark objects from scores)
        enrich_model_scores_with_benchmarks(model, context['benchmarks'])

        # Include current model in statistics calculation for consistency with leaderboard
        # (Ensures min/max values match what's shown in leaderboard grid)
        models_for_stats = public_models if model in public_models else public_models + [model]

        # Compute statistics (color, best, median) for visualization
        compute_score_statistics(model, models_for_stats)

        # Add per-benchmark ranking information using public models
        if hasattr(model, 'scores') and model.scores:
            try:
                add_benchmark_rankings(model, {'models': models_for_stats})
            except ValueError:
                pass

        # Build benchmark lookup map for template filters (keyed by versioned identifier)
        benchmark_lookup = {}
        for bench in context.get('benchmarks', []):
            # Get parent identifier if parent exists
            parent_id = None
            if hasattr(bench, 'parent') and bench.parent:
                if isinstance(bench.parent, dict):
                    parent_id = bench.parent.get('identifier')
                else:
                    parent_id = getattr(bench.parent, 'identifier', None)

            # Values of the v2 benchmark metadata record; region as its label (design 7.3)
            meta = model_page_meta(getattr(bench, 'benchmark_metadata', None))

            benchmark_lookup[bench.identifier] = {
                'short_name': bench.short_name,
                'version': bench.version,
                'url': getattr(bench, 'benchmark_url', None),
                'bibtex': getattr(bench, 'benchmark_bibtex', None),
                'depth': bench.depth,
                'number_of_all_children': bench.number_of_all_children,
                'benchmark_type_id': bench.benchmark_type_id,
                'parent_identifier': parent_id,
                'meta': meta if meta else None,
            }
        # Score / rank trend plots (trendMeta for sidebar lives inside plot JSON)
        version_markers = {}  # one first-score query for both plots of this request
        score_trend_plot_json = load_and_build_score_trend(model.model_id, domain, version_markers)
        rank_trend_plot_json = load_and_build_rank_trend(
            model.model_id, domain, focal_is_public=bool(getattr(model_obj, 'public', False)),
            version_markers=version_markers,
        )
        _score_tm = (score_trend_plot_json or {}).get('trendMeta') or {}
        _rank_tm = (rank_trend_plot_json or {}).get('trendMeta') or {}
        score_trend_sidebar_lines = _score_tm.get('defaultLines') or []
        rank_trend_sidebar_lines = _rank_tm.get('defaultLines') or []

        metadata_edit_url = None
        from benchmarks.model_metadata.github import configured, domains
        if model_obj.public and domain in domains() and configured():
            from django.urls import reverse
            metadata_edit_url = reverse('metadata-edit', kwargs={'domain': domain, 'id': id})

        submitter = submitter_label(model_obj, user)
        # Prepare the context for the template
        model_context = {
            'model': model,
            'metadata_edit_url': metadata_edit_url,
            'model_metadata': build_model_card_metadata(model, domain=domain)
                if model_obj.public or submission_details_visible else None,
            'benchmark_parents': context['benchmark_parents'],
            'uniform_parents': context['uniform_parents'],
            'not_shown_set': context['not_shown_set'],
            'BASE_DEPTH': context['BASE_DEPTH'],
            'domain': domain,
            'submission_details_visible': submission_details_visible,
            'has_user': user is not None,
            'user': user,
            'visibility': visibility,
            'model_name': display_model(model_obj, user),
            'submitter_name': submitter,
            'submitter_badges': submitter_badges(model_obj, user, submitter),
            'visual_degrees': model.visual_degrees,
            'layers': getattr(model, 'layers', None),
            'benchmark_lookup': benchmark_lookup,
            'score_trend_plot_json': score_trend_plot_json,
            'rank_trend_plot_json': rank_trend_plot_json,
            'score_trend_sidebar_lines': score_trend_sidebar_lines,
            'rank_trend_sidebar_lines': rank_trend_sidebar_lines,
        }
        # Set thread-local benchmark lookup for template filters
        _thread_locals.benchmark_lookup = benchmark_lookup

        _logger.debug("model context build time: %.3fs", time() - start_time)
        return render(request, 'benchmarks/model.html', model_context)
    except FinalModelContext.DoesNotExist:
        raise Http404(MODEL_NOT_FOUND)


# Generate per-benchmark rankings for a model
# This should be moved to database materialized view in future
def add_benchmark_rankings(model, reference_context):
    """
    Add per-benchmark ranking information to each score in the model.
    For both public and private models: compute rank against public models + self
    """
    # Get all public models for comparison
    public_models = [m for m in reference_context['models'] if getattr(m, 'public', True)]
    # Pre-compute scores for each benchmark to avoid repeated lookups
    benchmark_scores = {}
    for other_model in public_models + [model]:
        if getattr(other_model, 'model_id', None) == getattr(model, 'model_id', None):
            continue
        for other_score in getattr(other_model, 'scores', []) or []:
            if not isinstance(other_score, dict):
                continue
            versioned_id = other_score.get('versioned_benchmark_identifier')
            if not versioned_id:
                continue
            score_value = other_score.get('score_ceiled')
            if score_value in ('', 'X', None):
                continue
            try:
                score_float = float(score_value)
                if versioned_id not in benchmark_scores:
                    benchmark_scores[versioned_id] = []
                benchmark_scores[versioned_id].append(score_float)
            except (ValueError, TypeError):
                continue
    # Process scores
    for score in model.scores:
        if not isinstance(score, dict):
            continue
        versioned_benchmark_id = score.get('versioned_benchmark_identifier')
        if not versioned_benchmark_id:
            continue
        # If score is invalid, set rank to be same as invalid score
        # i.e., if score is empty, rank is empty. If score is "X", rank is "X", if score is nan, rank is nan
        # Allows us to preserve invalid state in the rank and avoid casting invalid score to float
        score_ceiled = score.get('score_ceiled')
        if score_ceiled in ('', 'X', None):
            score['rank'] = score_ceiled
            continue
        try:
            score_value = float(score_ceiled)
            all_scores = benchmark_scores.get(versioned_benchmark_id, [])
            # For aggregate roots, round both target and comparators to the same
            # 2-decimal ROUND_HALF_UP that the leaderboard's _rank_models uses, so
            # the displayed rank agrees with the leaderboard. Leaf benchmarks keep
            # full precision (more informative ranks per benchmark).
            if versioned_benchmark_id in _AGG_ROOT_BENCHMARK_IDS:
                target = _round_half_up_2dp(score_value)
                comparators = [_round_half_up_2dp(s) for s in all_scores]
            else:
                target = score_value
                comparators = all_scores
            # Sort scores in descending order and find the rank
            sorted_scores = sorted(comparators, reverse=True)
            # Find the position of the current score (1-indexed)
            # If there are ties, all tied scores get the same rank
            rank = 1
            for i, s in enumerate(sorted_scores):
                if s > target:
                    rank = i + 2  # +2 because we want 1-indexed and we're looking for the next position
                elif s == target:
                    rank = i + 1  # +1 for 1-indexed
                    break
            score['rank'] = rank
        except (ValueError, TypeError):
            score['rank'] = 'N/A'


def simplify_score(score):
    try:
        return float(score)
    except ValueError:  # score is '', 'X', or nan
        return 0


@register.filter
def score_style(score_ceiled):
    if not score_ceiled or score_ceiled == '' or score_ceiled == 'X':
        return score_ceiled
    try:
        return 100 * float(score_ceiled)
    except (ValueError, TypeError):
        return score_ceiled


def _get_benchmark_data(score_row, field, default=None):
    """
    Helper to get benchmark field from score_row.
    First tries score_row['benchmark'][field] (embedded data).
    Falls back to thread-local benchmark_lookup using versioned_benchmark_identifier.
    """
    if isinstance(score_row, dict):
        # Try embedded benchmark data first
        benchmark = score_row.get('benchmark', {})
        if field in benchmark and benchmark[field] is not None:
            return benchmark[field]

        # Fall back to thread-local lookup
        versioned_id = score_row.get('versioned_benchmark_identifier')
        if versioned_id:
            lookup = getattr(_thread_locals, 'benchmark_lookup', {})
            benchmark_data = lookup.get(versioned_id, {})
            return benchmark_data.get(field, default)

    # Handle namedtuple/object case
    if hasattr(score_row, 'benchmark'):
        return getattr(score_row.benchmark, field, default)

    return default


@register.filter
def is_parent(score_row_or_benchmark):
    """Check if benchmark has children. Accepts score_row or benchmark dict."""
    if isinstance(score_row_or_benchmark, dict):
        # If it's a score_row dict, get the children count via lookup
        versioned_id = score_row_or_benchmark.get('versioned_benchmark_identifier')
        if versioned_id:
            lookup = getattr(_thread_locals, 'benchmark_lookup', {})
            benchmark_data = lookup.get(versioned_id, {})
            return benchmark_data.get('number_of_all_children', 0) > 0

        # If it's a benchmark dict directly, check embedded children
        children = score_row_or_benchmark.get('children')
        if children is not None:
            return len(children) > 0

        # Fall back to lookup using identifier
        identifier = score_row_or_benchmark.get('identifier')
        if identifier:
            lookup = getattr(_thread_locals, 'benchmark_lookup', {})
            benchmark_data = lookup.get(identifier, {})
            return benchmark_data.get('number_of_all_children', 0) > 0
        return False
    return hasattr(score_row_or_benchmark, 'children') and len(score_row_or_benchmark.children) > 0


@register.filter
def should_hide(score_row_or_benchmark):
    """Check if benchmark should be hidden based on depth and identifier. Accepts score_row or benchmark dict."""
    if isinstance(score_row_or_benchmark, dict):
        # If it's a score_row dict, get depth and type via lookup
        versioned_id = score_row_or_benchmark.get('versioned_benchmark_identifier')
        if versioned_id:
            lookup = getattr(_thread_locals, 'benchmark_lookup', {})
            benchmark_data = lookup.get(versioned_id, {})
            depth = benchmark_data.get('depth', 0)
            benchmark_type_id = benchmark_data.get('benchmark_type_id', '')
            return depth >= 1 or benchmark_type_id.startswith('engineering')

        # If it's a benchmark dict directly
        depth = score_row_or_benchmark.get('depth')
        benchmark_type_id = score_row_or_benchmark.get('benchmark_type_id', '')

        # Fall back to lookup if not embedded
        if depth is None:
            identifier = score_row_or_benchmark.get('identifier')
            if identifier:
                lookup = getattr(_thread_locals, 'benchmark_lookup', {})
                benchmark_data = lookup.get(identifier, {})
                depth = benchmark_data.get('depth', 0)
                benchmark_type_id = benchmark_data.get('benchmark_type_id', '')
            else:
                depth = 0

        return depth >= 1 or benchmark_type_id.startswith('engineering')
    return score_row_or_benchmark.depth >= 1 or score_row_or_benchmark.benchmark_type_id.startswith('engineering')


@register.filter
def get_benchmark_short_name(score_row):
    """Get benchmark short name from score row dictionary"""
    return _get_benchmark_data(score_row, 'short_name', '')


@register.filter
def get_benchmark_version(score_row):
    """Get benchmark version from score row dictionary"""
    return _get_benchmark_data(score_row, 'version')


@register.filter
def get_benchmark_url(score_row):
    """Get benchmark URL from score row dictionary"""
    return _get_benchmark_data(score_row, 'url')


@register.filter
def get_benchmark_type_id(score_row):
    """Get benchmark type ID from score row dictionary"""
    return _get_benchmark_data(score_row, 'benchmark_type_id')


@register.filter
def get_benchmark_children_count(score_row):
    """Get number of children from score row dictionary"""
    return _get_benchmark_data(score_row, 'number_of_all_children', 0)


@register.filter
def scores_bibtex(scores):
    """Get unique bibtex entries from scores, using thread-local benchmark lookup."""
    bibtexs = []
    lookup = getattr(_thread_locals, 'benchmark_lookup', {})

    for score_row in scores:
        if isinstance(score_row, dict):
            if not score_row.get('score_ceiled'):
                continue

            # Try embedded bibtex first
            bibtex = score_row.get('benchmark', {}).get('bibtex')

            # Fall back to lookup
            if not bibtex:
                versioned_id = score_row.get('versioned_benchmark_identifier')
                if versioned_id:
                    benchmark_data = lookup.get(versioned_id, {})
                    bibtex = benchmark_data.get('bibtex')

            if bibtex:
                bibtexs.append(bibtex.strip())
        else:  # namedtuple
            if hasattr(score_row, 'score_ceiled') and score_row.score_ceiled and \
               hasattr(score_row, 'benchmark') and hasattr(score_row.benchmark, 'benchmark_type') and \
               score_row.benchmark.benchmark_type.reference:
                bibtex = score_row.benchmark.benchmark_type.reference.bibtex
                bibtex = bibtex.strip().strip('﻿')
                bibtexs.append(bibtex)

    # filter unique, maintain order
    if bibtexs:
        _, idx = np.unique(bibtexs, return_index=True)
        bibtexs = np.array(bibtexs)[np.sort(idx)]
    return bibtexs


@register.filter
def get_benchmark_depth(score_row):
    """Get benchmark depth from score row dictionary"""
    return _get_benchmark_data(score_row, 'depth', 0)


@register.filter
def get_score_color(score_row):
    """Get color style from score row dictionary"""
    return score_row.get('color', '')


@register.filter
def get_score_ceiled(score_row):
    """Get ceiled score from score row dictionary"""
    return score_row.get('score_ceiled', '')


@register.filter
def cap_score(value):
    """
    Cap a score value between 0 and 1 inclusive.
    Handles string values like '.415' or '1.1' as well as floats.
    Non-numeric values (like 'X' or '') are returned unchanged.
    """
    if value in ('', 'X', None):
        return value
    try:
        num = float(value)
        capped = max(0.0, min(1.0, num))
        # Preserve the original formatting style (leading dot for < 1)
        if capped < 1:
            # Format to 3 decimal places, strip leading zero
            return f'{capped:.3f}'.lstrip('0') or '0'
        else:
            return '1.0'
    except (ValueError, TypeError):
        return value


@register.filter
def get_score_best(score_row):
    """Get best score from score row dictionary"""
    try:
        return float(score_row.get('best', 0)) * 100  # Convert to percentage
    except (ValueError, TypeError):
        return 0

@register.filter
def get_score_median(score_row):
    """Get median score from score row dictionary"""
    try:
        return float(score_row.get('median', 0)) * 100  # Convert to percentage
    except (ValueError, TypeError):
        return 0

# Database returns layers in alphabetical order, so reorder them in specific sequence
@register.filter
def order_layers(layers_dict):
    """Order layers in the specific sequence: V1, V2, V4, IT"""
    if not layers_dict:
        return []
    # Define the desired order
    desired_order = ['V1', 'V2', 'V4', 'IT']
    # Create a list to store ordered items
    ordered_items = []
    # First add items in the desired order
    for key in desired_order:
        if key in layers_dict:
            ordered_items.append((key, layers_dict[key]))
    # Then add any remaining items that weren't in the desired order
    for key, value in layers_dict.items():
        if key not in desired_order:
            ordered_items.append((key, value))
    return ordered_items

@register.filter
def has_valid_score(score_row):
    """Check if the score row has a valid score (not X or empty)"""
    score = score_row.get('score_ceiled', '')
    return score and score != "X"


@register.filter
def get_benchmark_parent_identifier(score_row):
    """Get parent benchmark identifier from score row dictionary"""
    return _get_benchmark_data(score_row, 'parent_identifier')


@register.filter
def get_benchmark_meta(score_row):
    """Get benchmark meta dict from score row dictionary"""
    return _get_benchmark_data(score_row, 'meta')


@register.filter
def get_benchmark_meta_field(score_row, field):
    """Get specific field from benchmark meta"""
    meta = _get_benchmark_data(score_row, 'meta')
    if meta and isinstance(meta, dict):
        return meta.get(field)
    return None
