import fnmatch
import json
import logging
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

import numpy as np
from django.conf import settings
from django.shortcuts import render

from ..benchmark_metadata.filters import (REGION_ORDER, SPECIES_ORDER, filter_entry, options,
                                         public_data_value)
from ..benchmark_changes import changes_for_client
from ..models import Model
from ..public_names import has_at_sign, public_display_name
from ..utils import cache_get_context, cache_page_for_public_only, load_news
from .index import get_context, get_datetime_range

logger = logging.getLogger(__name__)

# Bump to drop cached leaderboard contexts and pages built under an older name rule.
LEADERBOARD_CACHE_PREFIX = "leaderboard-names2"


def leaderboard_submitter_name(submitter):
    """The submitter name a leaderboard row may show, or None.
    A name in the form of an email address (benchmarks.public_names), or equal to the
    account email or its exact domain, gives None. Every other name, "Anonymous User"
    included, is sent as stored. The email only feeds the check: it is never sent."""
    if not isinstance(submitter, dict):
        return None
    name = submitter.get('display_name')
    email = submitter.get('email')
    if public_display_name(name, email if isinstance(email, str) else None) is not None:
        return name
    if has_at_sign(name) or public_display_name(name) is not None:
        return None  # address form, or equal to the account email or its domain
    return name  # missing, anonymous or no letter: as stored, no address in it


def strip_version(identifier):
    """Normalize a benchmark identifier to its version-agnostic base (e.g.
    ``Ferguson2024_v0`` -> ``Ferguson2024``), matching how parent references are stored."""
    return identifier.split("_v")[0] if identifier else identifier


def matches_pattern(identifier, patterns):
    """Return True if ``identifier`` (version-stripped) matches any shell-style glob in
    ``patterns`` (e.g. ``Allen2022*``, ``*reverse_pls``)."""
    if not identifier:
        return False
    base = strip_version(identifier)
    return any(fnmatch.fnmatchcase(base, p) for p in patterns)


def get_benchmark_updates():
    """The benchmark-update registry, read from news.yaml. Each entry with a ``slug`` and
    ``benchmarks`` (glob patterns) defines a "+N NEW" set selectable via ``?new=<slug>``.
    ``leaderboard_default`` (default True) controls whether it is part of the no-param view."""
    updates = []
    for entry in load_news():
        if entry.get("slug") and entry.get("benchmarks"):
            updates.append({
                "slug": entry["slug"],
                "patterns": entry["benchmarks"],
                "default": entry["leaderboard_default"],
            })
    return updates


def count_new_leaves_per_parent(benchmarks, patterns):
    """Map each parent's version-stripped identifier to the number of its leaf descendants
    whose identifier matches ``patterns`` (aggregated up the full ancestor chain)."""
    bench_by_base = {strip_version(b.identifier): b for b in benchmarks}
    counts = defaultdict(int)
    for b in benchmarks:
        if b.number_of_all_children != 0 or not matches_pattern(b.identifier, patterns):
            continue
        current = b
        while current is not None and current.parent:
            parent_base = strip_version(current.parent["identifier"])
            counts[parent_base] += 1
            current = bench_by_base.get(parent_base)
    return counts


def json_serializable(obj):
    """Recursively convert NumPy and other types to Python native types"""
    if isinstance(obj, dict):
        return {k: json_serializable(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [json_serializable(i) for i in obj]
    elif isinstance(obj, tuple):
        return tuple(json_serializable(i) for i in obj)
    elif isinstance(obj, (np.integer, np.int64)):
        return int(obj)
    elif isinstance(obj, (np.floating, np.float64)):
        return float(obj)
    elif isinstance(obj, np.ndarray):
        return obj.tolist()
    elif isinstance(obj, np.bool_):
        return bool(obj)
    elif obj is None or obj == "X" or obj == "":
        return obj
    elif hasattr(obj, '__dict__'):
        return str(obj)
    return obj


def make_benchmark_groups(benchmarks):
    groups = defaultdict(list)
    for b in benchmarks:
        if b.number_of_all_children == 0:  # leaf benchmark
            parent_id = b.parent['identifier'] if b.parent else 'ungrouped'
            groups[parent_id].append({
                'identifier': b.identifier,
                'short_name': b.short_name,
            })
    return groups


def get_attr(obj, attr, default=None):
    if isinstance(obj, dict):
        return obj.get(attr, default)
    return getattr(obj, attr, default)


def normalize_id(identifier, domain="vision"):
    if identifier in (f'average_{domain}', f'average_{domain}_v0'):
        return None  # treat neural and behavior as root-level
    return identifier.split('_v')[0] if identifier else None


def build_benchmark_tree(benchmarks, parent_id=None, domain="vision"):
    tree = []

    for b in benchmarks:
        b_identifier = get_attr(b, 'identifier')
        b_short_name = get_attr(b, 'short_name')
        b_parent = get_attr(b, 'parent')

        b_parent_id = get_attr(b_parent, 'identifier') if b_parent else None

        if normalize_id(b_parent_id, domain) == normalize_id(parent_id, domain):
            node = {
                'id': b_identifier,
                'label': b_short_name
            }

            children = build_benchmark_tree(benchmarks, parent_id=b_identifier, domain=domain)
            if children:
                node['children'] = children

            tree.append(node)

    return tree


def round_up_aesthetically(value):
    """Round a number up to an aesthetically pleasing value (for range sliders)"""
    if value <= 0:
        return 100  # fallback

    # Convert to string to work with magnitude
    str_val = str(int(value))
    magnitude = len(str_val)

    if magnitude == 1:  # 1-9
        return 10
    elif magnitude == 2:  # 10-99
        return ((int(value) // 10) + 1) * 10
    elif magnitude == 3:  # 100-999
        return ((int(value) // 100) + 1) * 100
    elif magnitude == 4:  # 1000-9999
        return ((int(value) // 1000) + 1) * 1000
    else:  # 10000+
        # For very large numbers, round to nearest 10k, 100k, etc.
        power = 10 ** (magnitude - 2)
        return ((int(value) // power) + 1) * power


def build_benchmark_bibtex_map(benchmarks):
    """
    Create a minimal map of benchmark IDs to citation data for frontend use.
    Replaces full benchmark objects that were stored in each score (reducing payload size by ~80%).
    Only includes leaf benchmarks (those with actual scores/bibtex).
    """
    bibtex_map = {}
    for benchmark in benchmarks:
        # Only include leaf benchmarks with bibtex
        if benchmark.number_of_all_children == 0:
            if hasattr(benchmark, 'benchmark_bibtex') and benchmark.benchmark_bibtex:
                bibtex_map[benchmark.identifier] = {
                    'bibtex': benchmark.benchmark_bibtex,
                    'benchmark_type_id': benchmark.identifier.rsplit('_v', 1)[0] if '_v' in benchmark.identifier else benchmark.identifier
                }
    return bibtex_map


@cache_get_context(timeout=7 *24 * 60 * 60, key_prefix=LEADERBOARD_CACHE_PREFIX, use_compression=True)
def get_ag_grid_context(user=None, domain="vision", benchmark_filter=None, model_filter=None, show_public=False, force_user_cache=False, is_profile_view=False):
    """
    Get processed context data for AG Grid leaderboard.
    This function handles all the expensive data processing and is cached.
    """
    # Get the base context (with user context via decorator)
    context = get_context(user=user, domain=domain, show_public=show_public, force_user_cache=force_user_cache)

    # Extract model metadata for filters
    model_metadata = {
        'architectures': set(),
        'model_families': set(),
        'training_datasets': set(),
        'task_specializations': set(),
        'parameter_ranges': {'min': float('inf'), 'max': 0},
        'layer_ranges': {'min': float('inf'), 'max': 0},
        'size_ranges': {'min': float('inf'), 'max': 0},
        'runnable_options': set()
    }

    benchmark_metadata = {
        'regions': set(),
        'species': set(),
        'tasks': set(),
        'stimuli_ranges': {'min': float('inf'), 'max': 0},
        'ceiling_ranges': {'min': float('inf'), 'max': 0},
        'public_data_available': set()
    }

    # Process benchmarks to extract metadata (v2 records, design 7.2)
    for benchmark in context['benchmarks']:
        record = getattr(benchmark, 'benchmark_metadata', None) or {}
        if record.get('brain_region'):
            benchmark_metadata['regions'].add(record['brain_region'])
        if record.get('species'):
            benchmark_metadata['species'].add(record['species'])
        for task in record.get('tasks') or []:
            benchmark_metadata['tasks'].add(task)
        public = public_data_value(record)
        if public is not None:
            benchmark_metadata['public_data_available'].add(public)
        if record.get('stimulus_count'):
            benchmark_metadata['stimuli_ranges']['min'] = min(
                benchmark_metadata['stimuli_ranges']['min'], record['stimulus_count'])
            benchmark_metadata['stimuli_ranges']['max'] = max(
                benchmark_metadata['stimuli_ranges']['max'], record['stimulus_count'])

        if benchmark.number_of_all_children == 0 and benchmark.ceiling and benchmark.ceiling != 'X':
            try:
                ceiling_val = float(benchmark.ceiling)
                benchmark_metadata['ceiling_ranges']['min'] = min(
                    benchmark_metadata['ceiling_ranges']['min'], ceiling_val)
                benchmark_metadata['ceiling_ranges']['max'] = max(
                    benchmark_metadata['ceiling_ranges']['max'], ceiling_val)
            except (ValueError, TypeError):
                pass

    benchmark_metadata_list = []
    for benchmark in context['benchmarks']:
        metadata_entry = {
            'identifier': benchmark.identifier,
            **filter_entry(getattr(benchmark, 'benchmark_metadata', None)),
            'ceiling': None
        }

        # Extract ceiling for leaf benchmarks
        if benchmark.number_of_all_children == 0 and benchmark.ceiling and benchmark.ceiling != 'X':
            try:
                metadata_entry['ceiling'] = float(benchmark.ceiling)
            except (ValueError, TypeError):
                pass

        benchmark_metadata_list.append(metadata_entry)

    # Build a lookup for model group membership (group field lives on brainscore_model)
    model_ids = [m.model_id for m in context['models']]
    group_lookup = dict(
        Model.objects.filter(id__in=model_ids).values_list('id', 'group')
    )

    # Build `row_data` from materialized-view models WITH metadata
    row_data = []
    for model in context['models']:
        # Check if user is the owner of this model
        is_owner = False
        if user and not user.is_superuser:
            model_user_id = model.user.get('id') if isinstance(model.user, dict) else getattr(model.user, 'id', None)
            is_owner = (model_user_id == user.id) if model_user_id else False

        # base fields
        rd = {
            'id': model.model_id,
            'rank': model.rank,
            'model': {
                'id': model.model_id,
                'name': model.name,
                'submitter': leaderboard_submitter_name(model.submitter)
            },
            'public': model.public,
            'is_owner': is_owner,
            # Submission timestamp for wayback filtering (exclude models that didn't exist yet)
            'submission_timestamp': model.timestamp.isoformat() if model.timestamp else None
        }

        # Process model metadata if available
        metadata = {}
        if hasattr(model, 'model_meta') and model.model_meta:
            meta = model.model_meta

            # Extract metadata for this model
            metadata = {
                'architecture': meta.get('architecture', ''),
                'model_family': meta.get('model_family', ''),
                'total_parameter_count': meta.get('total_parameter_count', 0),
                'total_layers': meta.get('total_layers', 0),
                'model_size_mb': meta.get('model_size_mb', 0),
                'runnable': meta.get('runnable', False),
                'training_dataset': meta.get('training_dataset', ''),
                'task_specialization': meta.get('task_specialization', ''),
                'group': group_lookup.get(model.model_id)
            }

            # Collect values for filter options
            if meta.get('architecture'):
                # Split by comma and strip whitespace
                architectures = [arch.strip() for arch in meta['architecture'].split(',')]
                for arch in architectures:
                    if arch:  # Only add non-empty values
                        model_metadata['architectures'].add(arch)

            if meta.get('model_family'):
                families = [fam.strip() for fam in meta['model_family'].split(',')]
                for fam in families:
                    if fam:
                        model_metadata['model_families'].add(fam)

            if meta.get('training_dataset'):
                datasets = [ds.strip() for ds in meta['training_dataset'].split(',')]
                for ds in datasets:
                    if ds:
                        model_metadata['training_datasets'].add(ds)

            if meta.get('task_specialization'):
                specs = [spec.strip() for spec in meta['task_specialization'].split(',')]
                for spec in specs:
                    if spec:
                        model_metadata['task_specializations'].add(spec)

            # Parameter Count (convert to millions for display)
            if meta.get('total_parameter_count'):
                param_count_millions = meta['total_parameter_count'] / 1_000_000
                model_metadata['parameter_ranges']['min'] = min(
                    model_metadata['parameter_ranges']['min'],
                    param_count_millions
                )
                model_metadata['parameter_ranges']['max'] = max(
                    model_metadata['parameter_ranges']['max'],
                    param_count_millions
                )

            # Layer Count
            if meta.get('total_layers'):
                model_metadata['layer_ranges']['min'] = min(
                    model_metadata['layer_ranges']['min'],
                    meta['total_layers']
                )
                model_metadata['layer_ranges']['max'] = max(
                    model_metadata['layer_ranges']['max'],
                    meta['total_layers']
                )

            # Model Size (MB)
            if meta.get('model_size_mb'):
                model_metadata['size_ranges']['min'] = min(
                    model_metadata['size_ranges']['min'],
                    meta['model_size_mb']
                )
                model_metadata['size_ranges']['max'] = max(
                    model_metadata['size_ranges']['max'],
                    meta['model_size_mb']
                )

            # Runnable
            if 'runnable' in meta and meta['runnable'] is not None:
                model_metadata['runnable_options'].add(meta['runnable'])
        else:
            # Default metadata if none exists
            metadata = {
                'architecture': '',
                'model_family': '',
                'total_parameter_count': 0,
                'total_layers': 0,
                'model_size_mb': 0,
                'runnable': False,
                'training_dataset': '',
                'task_specialization': '',
                'group': group_lookup.get(model.model_id)
            }

        # Add metadata to row data
        rd['metadata'] = metadata

        # now flatten out each score dict
        for score in model.scores or []:
            vid = score.get('versioned_benchmark_identifier')
            # fallback for missing IDs
            if not vid:
                continue

            # Round score to 2 decimal places for display
            # This ensures consistency between ranking and display
            raw_score = score.get('score_ceiled', 'X')

            if raw_score and raw_score != 'X' and raw_score != '':
                try:
                    rounded = Decimal(str(raw_score)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                    display_value = format(rounded, 'f')
                except (ValueError, TypeError):
                    display_value = raw_score
            else:
                display_value = raw_score

            # Only the value is always present; wayback/timeline fields are omitted when
            # empty so ~88k cells don't each carry null placeholders (frontend null-checks them).
            cell = {'value': display_value}
            for key, src in (('timestamp', 'end_timestamp'),
                             ('version_valid_from', 'version_valid_from'),
                             ('version_valid_to', 'version_valid_to'),
                             ('historical_versions', 'historical_versions')):
                val = score.get(src)
                if val:
                    cell[key] = val
            rd[vid] = cell
        row_data.append(rd)

    # A benchmark version's validity window is the same for every model, so columns where
    # all cells agree ship it once in `version_windows`; the template re-attaches it per cell.
    version_windows = {}
    for key in ('version_valid_from', 'version_valid_to'):
        seen = {}
        for rd in row_data:
            for vid, cell in rd.items():
                if isinstance(cell, dict) and 'value' in cell:
                    seen.setdefault(vid, set()).add(cell.get(key))
        for vid, values in seen.items():
            if len(values) == 1 and None not in values:
                version_windows.setdefault(vid, {})[key] = values.pop()
    for rd in row_data:
        for vid, window in version_windows.items():
            cell = rd.get(vid)
            if cell is not None:
                for key in window:
                    del cell[key]

    # Build `column_defs` to show only root-level parents first,
    # then grouping rows and leaves hidden by default.
    # Rank & Model pinned columns
    column_defs = [
        {'field': 'rank',
         'headerName': 'Rank',
         'pinned': 'left',
         'lockPosition': True,
         'suppressMovable': True,
         'width': 100,
         'filter': False
         },
        {'field': 'model',
         'headerName': 'Model',
         'pinned': 'left',
         'lockPosition': True,
         'suppressMovable': True,
         'width': 400,
         'minWidth': 180,
         'resizable': True,
         'cellRenderer': 'modelCellRenderer',
         'comparator': 'modelComparator',
         'getQuickFilterText': 'function(params) { return params.value?.name || ""; }'
         }
    ]

    # Add public/private toggle column for authenticated users in profile view only
    # Only show on profile pages, not main leaderboard
    if is_profile_view and user and not user.is_superuser:
        public_toggle_column = {
            'field': 'public_toggle',
            'headerName': 'Public',
            'pinned': 'left',
            'width': 80,
            'filter': False,
            'sortable': False,
            'cellRenderer': 'publicToggleCellRenderer',
            'headerClass': 'text-center'
        }
        column_defs.append(public_toggle_column)

    # Build benchmark ID -> root parent mapping for color palette selection
    benchmark_root_parent_map = {}
    bench_by_id = {b.identifier: b for b in context['benchmarks']}

    def find_root_parent(benchmark):
        """Find the root parent (top-level category) for a benchmark."""
        current = benchmark
        while current.parent:
            parent_obj = bench_by_id.get(current.parent['identifier'])
            if parent_obj is None:
                break
            current = parent_obj
        return current.identifier

    # Build the mapping for all benchmarks
    for b in context['benchmarks']:
        benchmark_root_parent_map[b.identifier] = find_root_parent(b)

    # "+N NEW" header badges: per-update counts (selectable via ?new=<slug>) plus the
    # default-view union. Counts are static (cached); the client picks which to show.
    benchmark_updates = get_benchmark_updates()
    slug_leaf_counts = {u['slug']: count_new_leaves_per_parent(context['benchmarks'], u['patterns'])
                        for u in benchmark_updates}
    default_patterns = [p for u in benchmark_updates if u['default'] for p in u['patterns']]
    default_leaf_counts = count_new_leaves_per_parent(context['benchmarks'], default_patterns)

    def new_count_context(field):
        base = strip_version(field)
        per_slug = {slug: counts[base] for slug, counts in slug_leaf_counts.items() if counts.get(base)}
        return {'newLeafCounts': per_slug, 'newLeafCountDefault': default_leaf_counts.get(base, 0)}

    # Root parents (no parent ⇒ visible)
    root_parents = [b for b in context['benchmarks'] if not b.parent]
    for b in root_parents:
        field = b.identifier
        column_defs.append({
            'field': field,
            'headerName': b.short_name,
            'headerComponent': 'expandableHeaderComponent',
            'cellRenderer': 'scoreCellRenderer',
            'hide': False,
            'sortable': True,
            'width': 150,
            'context': {
                'parentField': None,
                'benchmarkId': field,
                'rootParent': benchmark_root_parent_map.get(field),
                **new_count_context(field)
            }
        })

    # All other groupings (version==0 & has parent) hidden initially
    groupings = [b for b in context['benchmarks'] if b.parent and b.version == 0]
    for b in groupings:
        field = b.identifier
        parent_field = b.parent['identifier']
        hide = not parent_field.startswith(f'average_{domain}')  # show if neural or behavioral
        column_defs.append({
            'field': field,
            'headerName': b.short_name,
            'headerComponent': 'expandableHeaderComponent',
            'cellRenderer': 'scoreCellRenderer',
            'hide': hide,
            'sortable': True,
            'width': 150,
            'context': {
                'parentField': parent_field,
                'benchmarkId': field,
                'rootParent': benchmark_root_parent_map.get(field),
                **new_count_context(field)
            }
        })

    # sorting so roots
    priority_order = ['average', 'neural', 'behavior', 'engineering']

    def get_priority(field):
        if not isinstance(field, str):
            return 999  # fallback for unexpected values
        prefix = field.split('_')[0]
        return priority_order.index(prefix) if prefix in priority_order else 999

    column_defs.sort(key=lambda col: get_priority(col.get('field')))

    # Leaf benchmarks hidden initially
    leaves = [b for b in context['benchmarks'] if b.number_of_all_children == 0]
    for b in leaves:
        field = b.identifier
        parent_field = b.parent['identifier']
        column_defs.append({
            'field': field,
            'width': 150,
            'headerName': b.short_name,
            'headerComponent': 'leafComponent',
            'cellRenderer': 'scoreCellRenderer',
            'hide': True,
            'sortable': True,
            'context': {
                'parentField': parent_field,
                'rootParent': benchmark_root_parent_map.get(field),
                'newUpdates': [u['slug'] for u in benchmark_updates if matches_pattern(field, u['patterns'])],
                'isNewDefault': matches_pattern(field, default_patterns)
            }
        })

    # Convert filter metadata to frontend-friendly format
    filter_options = {
        'architectures': sorted(list(model_metadata['architectures'])),
        'model_families': sorted(list(model_metadata['model_families'])),
        'training_datasets': sorted(list(model_metadata['training_datasets'])),
        'task_specializations': sorted(list(model_metadata['task_specializations'])),
        'parameter_ranges': {
            'min': 0,  # Always start at 0
            'max': round_up_aesthetically(model_metadata['parameter_ranges']['max']) if
            model_metadata['parameter_ranges']['max'] > 0 else 100
        },
        'layer_ranges': {
            'min': 0,  # Always start at 0
            'max': round_up_aesthetically(model_metadata['layer_ranges']['max']) if model_metadata['layer_ranges'][
                                                                                        'max'] > 0 else 500
        },
        'size_ranges': {
            'min': 0,  # Always start at 0
            'max': round_up_aesthetically(model_metadata['size_ranges']['max']) if model_metadata['size_ranges'][
                                                                                       'max'] > 0 else 1000
        },
        'runnable_options': sorted(list(model_metadata['runnable_options'])),
        # Pairs of token and label in vocabulary order (design 7.2).
        'benchmark_regions': options(benchmark_metadata['regions'], REGION_ORDER),
        'benchmark_species': options(benchmark_metadata['species'], SPECIES_ORDER),
        'benchmark_tasks': sorted(list(benchmark_metadata['tasks'])),
        'stimuli_ranges': {
            'min': 0,
            'max': round_up_aesthetically(benchmark_metadata['stimuli_ranges']['max']) if benchmark_metadata['stimuli_ranges']['max'] > 0 else 1000
        },
        'ceiling_ranges': {
            'min': 0,
            'max': min(1.0, round(benchmark_metadata['ceiling_ranges']['max'] + 0.05, 2))
                   if benchmark_metadata['ceiling_ranges']['max'] > 0 else 1.0
        }
    }

    # Compute datetime range for wayback timestamp filter
    datetime_range = get_datetime_range(domain=domain)
    if datetime_range:
        # Parse the timestamps to get Unix timestamps for the slider
        min_timestamp = datetime.fromisoformat(datetime_range['min'])
        max_timestamp = datetime.fromisoformat(datetime_range['max'])
        filter_options['datetime_range'] = {
            'min': datetime_range['min'],
            'max': datetime_range['max'],
            'min_unix': int(min_timestamp.timestamp()),
            'max_unix': int(max_timestamp.timestamp())
        }

    # 4) Attach JSON-serialized data to template context
    context['column_defs'] = json.dumps(column_defs)
    context['benchmark_groups'] = json.dumps(make_benchmark_groups(context['benchmarks']))
    context['filter_options'] = json.dumps(filter_options)
    context['benchmark_metadata'] = json.dumps(benchmark_metadata_list)
    filtered_benchmarks = [b for b in context['benchmarks'] if b.identifier != f'average_{domain}_v0']
    context['benchmark_tree'] = json.dumps(build_benchmark_tree(filtered_benchmarks, domain=domain))

    # Create benchmark bibtex map for citation export
    context['benchmark_bibtex_map'] = json.dumps(build_benchmark_bibtex_map(context['benchmarks']))

    # Create simple benchmark ID mapping for frontend navigation links
    benchmark_ids = {}
    for benchmark in context['benchmarks']:
        if benchmark.id:  # Only include benchmarks with valid IDs
            benchmark_ids[benchmark.identifier] = benchmark.id

    # Optimized payload - removed benchmark objects from individual scores to reduce size
    minimal_context = {
        # Essential frontend data (already JSON strings - reuse from context to avoid double encoding)
        'row_data': json.dumps([json_serializable(r) for r in row_data]),
        'column_defs': context['column_defs'],
        'benchmark_groups': context['benchmark_groups'],
        'filter_options': context['filter_options'],
        'benchmark_metadata': context['benchmark_metadata'],
        'benchmark_tree': context['benchmark_tree'],
        'benchmark_ids': json.dumps(benchmark_ids),
        'version_windows': json.dumps(json_serializable(version_windows)),
        'benchmark_bibtex_map': context['benchmark_bibtex_map'],
        # Recorded reasons for version changes of the shown leaf benchmarks (benchmark_changes.yaml).
        'benchmark_changes': json.dumps(changes_for_client([b.identifier for b in leaves])),

        # Essential metadata
        'domain': context['domain'],
        'has_user': context.get('has_user', False),

        # Citation info
        'citation_general_url': context.get('citation_general_url', ''),
        'citation_general_title': context.get('citation_general_title', ''),
        'citation_general_bibtex': context.get('citation_general_bibtex', ''),
        'citation_domain_url': context.get('citation_domain_url', ''),
        'citation_domain_title': context.get('citation_domain_title', ''),
        'citation_domain_bibtex': context.get('citation_domain_bibtex', ''),
    }

    # Escape script-context characters so a "</script>" inside any user-influenced value
    # (e.g. a model or submitter name) cannot break out of the inline <script> that assigns
    # window.DJANGO_DATA. The \uXXXX forms are valid JSON and parse back to the same data.
    script_blob_keys = (
        'row_data', 'version_windows', 'column_defs', 'benchmark_groups', 'filter_options',
        'benchmark_metadata', 'benchmark_tree', 'benchmark_ids', 'benchmark_bibtex_map',
        'benchmark_changes',
    )
    for key in script_blob_keys:
        minimal_context[key] = (minimal_context[key]
                                .replace('<', '\\u003c')
                                .replace('>', '\\u003e')
                                .replace('&', '\\u0026'))

    return minimal_context


def ag_grid_leaderboard_shell(request, domain: str):
    """
    Lightweight shell view that loads immediately with just the app structure
    """
    # Minimal context for the shell - just domain info
    context = {
        'domain': domain,
        'domain_display': domain.capitalize(),
    }
    return render(request, 'benchmarks/leaderboard/ag-grid-leaderboard-shell.html', context)

@cache_page_for_public_only(timeout=60 * 60 * 7 * 24, key_prefix=LEADERBOARD_CACHE_PREFIX)  # Cache public view for 7 days
def ag_grid_leaderboard_content(request, domain: str):
    """
    Heavy content view that returns just the leaderboard content via AJAX
    Supports include_public parameter for profile views
    """
    # Check if this is a user-specific view request
    user_view = request.GET.get('user_view', 'false').lower() == 'true'

    if user_view and request.user.is_authenticated:
        # Profile view - check include_public parameter
        user = request.user
        include_public = request.GET.get('include_public', 'false').lower() in ('1', 'true', 'yes')
        # For profile views, always use show_public=False to ensure user-specific caching
        # The include_public parameter controls the data filtering, not the cache strategy
        show_public = include_public  # This controls what data is included
        cache_suffix = f"user_{user.id}_public_{include_public}"
    else:
        # Public leaderboard (default)
        user = None
        show_public = True
        include_public = True
        cache_suffix = "public"

    # For profile views, force user-specific caching to prevent cache collision
    force_user_cache = user_view and user is not None
    context = get_ag_grid_context(user=user, domain=domain, show_public=show_public, force_user_cache=force_user_cache, is_profile_view=user_view)

    # Add template-specific flags (these don't need caching as they're lightweight)
    context['include_public'] = include_public
    context['has_user'] = user is not None
    context['is_profile_view'] = user_view  # Flag to indicate if this is a profile view
    context['show_species_filter'] = getattr(settings, 'SHOW_SPECIES_FILTER', False)

    # Return the full AG-Grid template
    return render(request, 'benchmarks/leaderboard/ag-grid-leaderboard-content.html', context)
