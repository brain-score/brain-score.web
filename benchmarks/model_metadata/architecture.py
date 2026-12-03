"""Read the model metadata used for Compare filters and plot colors."""
import csv
from functools import lru_cache
from pathlib import Path

CATALOG_PATH = Path(__file__).parent / 'data' / 'models.csv'


@lru_cache(maxsize=1)
def _load_architectures(path, modified_ns):
    # The timestamp invalidates the projection when the catalog is replaced.
    with path.open(newline='', encoding='utf-8-sig') as stream:
        return {
            (row['domain'].strip().casefold(), row['identifier'].strip().casefold()):
                row['architecture_family'].strip() or None
            for row in csv.DictReader(stream)
        }


def get_csv_architecture(domain, identifier):
    """Return the architecture family for one checkpoint, or None if it is not listed.

    The catalog is keyed by domain and identifier. Ignore case and surrounding
    whitespace, but do not guess matches between different checkpoints.
    """
    try:
        modified_ns = CATALOG_PATH.stat().st_mtime_ns
    except FileNotFoundError:
        return None
    return _load_architectures(CATALOG_PATH, modified_ns).get(
        (domain.strip().casefold(), (identifier or '').strip().casefold()))


@lru_cache(maxsize=1)
def _load_compare_tags(path, modified_ns):
    with path.open(newline='', encoding='utf-8-sig') as stream:
        return {
            (row['domain'].strip().casefold(), row['identifier'].strip().casefold()): {
                'parameter_count': row.get('parameter_count', '').strip() or None,
                'supervision': row.get('supervision_type', '').strip() or None,
                'training_data': row.get('dataset_summary', '').strip() or None,
            }
            for row in csv.DictReader(stream)
        }


def get_csv_compare_tags(domain, identifier):
    """Return the catalog fields used to filter and color models in Compare."""
    try:
        modified_ns = CATALOG_PATH.stat().st_mtime_ns
    except FileNotFoundError:
        return {}
    return _load_compare_tags(CATALOG_PATH, modified_ns).get(
        (domain.strip().casefold(), (identifier or '').strip().casefold()), {})
