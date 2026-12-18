"""Parent suggestions for the "Model lineage" rows of the model metadata editor.

* **Options** of the parent name field (one ``<datalist>`` for the page): the
  public site models of the domain, never the edited model, and the parent names
  that records of the domain already use, one option for each normalized name
  (``repository._parent_name_key``) with its most used spelling, so that
  contributors choose the same spelling and siblings group.
* **Identifier** of an option: a public model gives its own name. A recorded
  parent name gives the one identifier that records use with it, or none if they
  use none or more than one.
* **Visibility**: the rule of the lineage card. A name or an identifier that is
  only a private site model (case and outer spaces ignored) is never put on the
  page. If the site pages cannot be read, there are no suggestions.
* **Suggestion from the model name**: for a model without a recorded parent,
  the architecture that its name gives (``name_architecture``), spelled as
  records most often spell it, else as its label.

The editor only offers values: the browser fills the form, the contributor
sends it, and the server validates what is sent as before.
"""
import logging
from collections import Counter, defaultdict

from .name_architecture import architecture_for_name
from .repository import _parent_name_key

_logger = logging.getLogger(__name__)

LINEAGE_PATH = '/lineage/base_models'
DATALIST_ID = 'metadata-lineage-names'


def _site_names_and_parents(domain):
    """Site model names and recorded parents of the domain, in one query.

    Rows: ``(kind, name, identifier, public)``; kind 0 is a site model page,
    kind 1 a recorded relationship (``base_name``, ``base_identifier``).
    """
    from django.db.models import BooleanField, CharField, F, IntegerField, Value
    from benchmarks.models import FinalModelContext, ModelMetadataRelationship

    columns = ('row_kind', 'row_name', 'row_identifier', 'row_public')
    pages = FinalModelContext.objects.filter(domain=domain).order_by().annotate(
        row_kind=Value(0, output_field=IntegerField()), row_name=F('name'),
        row_identifier=Value(None, output_field=CharField()),
        row_public=F('public')).values_list(*columns)
    parents = ModelMetadataRelationship.objects.filter(
        record__domain__iexact=domain).order_by().annotate(
            row_kind=Value(1, output_field=IntegerField()), row_name=F('base_name'),
            row_identifier=F('base_identifier'),
            row_public=Value(None, output_field=BooleanField())).values_list(*columns)
    return list(pages.union(parents, all=True))


def lineage_suggestions(domain, model_name):
    """``{'options': [...], 'parent_names': {key: spelling}, 'private_only': set}``, or ``None``.

    Each option is ``{'value', 'identifier', 'kind'}``; kind is ``'parent'`` or
    ``'model'``. ``None`` (logged) when the site pages cannot be read.
    """
    try:
        rows = _site_names_and_parents(domain)
    except Exception:  # suggestions are optional; the editor works without them
        _logger.exception("Could not read site model pages; the editor shows no parent suggestions")
        return None
    own = (model_name or '').strip().lower()
    own_key = _parent_name_key(own)
    public, private = {}, set()
    spellings, identifiers = defaultdict(Counter), defaultdict(set)
    for kind, name, identifier, is_public in rows:
        if kind == 0:
            lower = (name or '').strip().lower()
            if is_public:
                if lower not in public or name < public[lower]:
                    public[lower] = name
            else:
                private.add(lower)
            continue
        spelling = (name or '').strip()
        key = _parent_name_key(spelling)
        if not key:
            continue
        spellings[key][spelling] += 1
        if identifier and identifier.strip():
            identifiers[key].add(identifier.strip())
    private_only = private - set(public)

    def hidden(name):
        return name.strip().lower() in private_only

    models = sorted((name for lower, name in public.items() if lower != own), key=str.casefold)
    model_values = set(models)
    parent_options, parent_names = [], {}
    for key, counter in spellings.items():
        if key == own_key:
            continue
        ranked = sorted(counter.items(), key=lambda item: (-item[1], item[0].casefold(), item[0]))
        spelling = next((value for value, _ in ranked if not hidden(value)), None)
        if spelling is None:
            continue
        parent_names[key] = spelling
        if spelling in model_values:
            continue  # the model option already offers this value
        used = identifiers[key]
        identifier = next(iter(used)) if len(used) == 1 else ''
        if identifier and (hidden(identifier) or identifier.lower() == own):
            identifier = ''
        parent_options.append({'value': spelling, 'identifier': identifier, 'kind': 'parent'})
    parent_options.sort(key=lambda option: option['value'].casefold())
    return {
        'options': parent_options + [
            {'value': name, 'identifier': name, 'kind': 'model'} for name in models],
        'parent_names': parent_names,
        'private_only': private_only,
    }


def name_suggestion(model_name, domain, suggestions):
    """The parent name that the model name suggests, or ``None``."""
    architecture = architecture_for_name(model_name or '', domain)
    if architecture is None or architecture.key == _parent_name_key(model_name):
        return None  # no known architecture, or the model is the architecture itself
    name = suggestions['parent_names'].get(architecture.key, architecture.label)
    if name.strip().lower() in suggestions['private_only']:
        return None
    return name


def editor_lineage(entry, domain, model_name):
    """What the lineage rows of the editor show, or ``None`` if the lineage is locked.

    ``{'datalist_id', 'options', 'from_name'}``: ``options`` is empty and
    ``from_name`` is ``None`` when the site pages cannot be read. A locked
    (verified) lineage shows none of it and costs no query.
    """
    from .policy import editability

    editable, _ = editability(entry, LINEAGE_PATH)
    if not editable:
        return None
    suggestions = lineage_suggestions(domain, model_name)
    if suggestions is None:
        return {'datalist_id': DATALIST_ID, 'options': [], 'from_name': None}
    recorded = (entry.get('lineage') or {}).get('base_models')
    return {
        'datalist_id': DATALIST_ID,
        'options': suggestions['options'],
        'from_name': None if recorded else name_suggestion(model_name, domain, suggestions),
    }
