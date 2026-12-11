"""The editor form of one benchmark entry; it changes the repository document only.

It uses the parts of the model editor (``model_metadata.editor``): the proposal
form with its source and reason, the section layout, the change list and the
``probable`` evidence of each changed path. A field is the value of a path of the
benchmark's type and its companions (``_description``, ``_unit``, ``_tags``). Other
keys (``_brainscore``, notes, unknown keys) are kept as they are.
"""

import re
from copy import deepcopy

from django import forms

from benchmarks.model_metadata.editor import (
    MetadataText,
    ProposalForm,
    cite_source,
    describe_changes,
    editor_sections,
    normalized,
)
from benchmarks.model_metadata.kinds import BENCHMARK
from .labels import is_proposal_source, path_label, section_label, source_label

PARTS = ("value", "description", "unit", "tags")
SUFFIX_ORDER = ("description", "unit", "tags", "brainscore")
INTEGER = re.compile(r"\s*\d+\s*")
NUMBER = re.compile(r"\s*(\d+(\.\d*)?|\.\d+)([eE][-+]?\d+)?\s*")
TAG_SPLIT = re.compile(r"[,\s]+")


def section_labels(template):
    """Top-level section slug -> label, in the order of the type's paths."""
    from brainscore_core.metadata.benchmarks import PATH_SETS

    labels = {}
    for path in PATH_SETS[template]:
        slug = path.split("/")[1]
        labels.setdefault(slug, section_label(slug))
    return labels


def as_text(value):
    """The form text of a stored value."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def parse(kind, text):
    """A form text as a value of ``kind``; other texts stay text for the core check.

    On a number or boolean path a text is valid only as a missing-value text
    (``Not stated``, ``N/A``, ``Runtime only``), which core validation checks.
    """
    if text is None or not text.strip():
        return None
    if kind in (int, float) and INTEGER.fullmatch(text):
        return int(text)
    if kind is float and NUMBER.fullmatch(text):
        return float(text)
    if kind is bool and text.strip().lower() in ("true", "false"):
        return text.strip().lower() == "true"
    return text


def same(current, new):
    """Equal values; ``8`` and ``8.0`` are equal, ``true`` and ``1`` are not."""
    return normalized(current) == normalized(new) and (
        isinstance(current, bool) == isinstance(new, bool))


def _rank(order, node_path, key):
    """The place of ``key`` in a node: the type's path order, companions after their value."""
    path = f"{node_path}/{key}"
    for position, suffix in enumerate(SUFFIX_ORDER, start=1):
        base = f"{node_path}/{key[:-len(suffix) - 1]}"
        if key.endswith("_" + suffix) and base in order:
            return (order.index(base), position)
    indexes = [i for i, known in enumerate(order) if known == path or known.startswith(path + "/")]
    return (min(indexes), 0) if indexes else (len(order), 0)


def _insert(node, node_path, key, value, order):
    """Set ``node[key]``; a new key goes to its place in the type's order, others keep theirs."""
    if key in node:
        node[key] = value
        return
    rank = _rank(order, node_path, key)
    items = list(node.items())
    position = next((i for i, (other, _) in enumerate(items)
                     if _rank(order, node_path, other) > rank), len(items))
    items.insert(position, (key, value))
    node.clear()
    node.update(items)


def _parent(entry, path, order):
    """The mapping that holds the value key of ``path``; missing sections are added in order."""
    node, node_path = entry, ""
    for part in path.strip("/").split("/")[:-1]:
        if not isinstance(node.get(part), dict):
            _insert(node, node_path, part, {}, order)
        node, node_path = node[part], f"{node_path}/{part}"
    return node, node_path


def read_field(entry, path):
    """A field as the change list shows it: the value, or the value with its companions."""
    from brainscore_core.metadata.benchmarks import companion
    from brainscore_core.metadata.contract import get_path

    value = get_path(entry, path)
    extra = {part: companion(entry, path, part) for part in PARTS[1:]}
    extra = {part: item for part, item in extra.items() if item not in (None, [])}
    if not extra:
        return value
    return {"value": value, **extra}


def covering_assertion(entry, path, own=True):
    """The assertion whose status the card shows for ``path``: the longest covering path.

    Core's lookup: the assertions ``related`` to the path (core ``policy.related``) that
    are the path itself or a section above it; the longest one wins, as in core
    ``benchmarks.to_tables``. With ``own=False`` only a section above the path counts.
    """
    from brainscore_core.metadata.policy import related

    covering = [a for a in entry.get("assertions", []) if related(a["path"], path)
                and ((own and a["path"] == path) or path.startswith(a["path"] + "/"))]
    return max(covering, key=lambda a: len(a["path"])) if covering else None


def status_of(entry, path):
    """The status the card shows for ``path``, or None."""
    covering = covering_assertion(entry, path)
    return covering["status"] if covering else None


def add_benchmark_evidence(updated, changed, value_changed, cleaned_data):
    """Cite the proposal source for each changed path; nothing curated is removed.

    Core allows one assertion for each path. The status of a field changes only when
    its value changes: then it becomes ``probable`` (the curated status described the
    old value). An existing assertion of the path keeps its note and its sources and
    gets the new source. A path with no assertion of its own gets a new assertion with
    the new source: ``probable`` after a value change or when no section covers it;
    after a change of description, unit or tags only, the status of the covering
    section (never ``verified``: a verified section locks the field).
    """
    source_id = cite_source(updated, cleaned_data)
    assertions = updated.setdefault("assertions", [])
    for path in changed:
        existing = next((a for a in assertions if a["path"] == path), None)
        if existing is None:
            section = None if path in value_changed else covering_assertion(updated, path, own=False)
            status = section["status"] if section and section["status"] != "verified" else "probable"
            assertions.append({"path": path, "status": status, "sources": [source_id]})
            continue
        sources = existing.setdefault("sources", [])
        if source_id not in sources:
            sources.append(source_id)
        if path in value_changed:
            existing["status"] = "probable"


def review_source_label(ref, source):
    """A kept source on the review page: its key, or host and URL for a website proposal source."""
    if not is_proposal_source(ref):
        return ref
    source = source or {}
    url = source.get("url")
    label = source_label(dict(source, name=ref))
    return f"{label} ({url})" if isinstance(url, str) and url else label


def describe_benchmark_changes(entry, updated, paths):
    """The change list of the review page, with the evidence of each changed path."""
    template = entry["common"]["benchmark_type"]
    changes = describe_changes(entry, updated, paths, labels=section_labels(template),
                               label=path_label, read=read_field)
    for change, path in zip(changes, paths):
        before = next((a for a in entry.get("assertions", []) if a["path"] == path), {})
        after = next((a for a in updated.get("assertions", []) if a["path"] == path), {})
        added = [ref for ref in after.get("sources", []) if ref not in before.get("sources", [])]
        note = before.get("note") or ""
        change["evidence"] = {
            "status_before": status_of(entry, path) or "none",
            "status_after": status_of(updated, path) or "none",
            "kept_sources": list(before.get("sources", [])),
            "kept_labels": [review_source_label(ref, entry.get("sources", {}).get(ref))
                            for ref in before.get("sources", [])],
            "added_sources": [dict(updated["sources"][ref], name=ref,
                                   label=source_label(dict(updated["sources"][ref], name=ref)))
                              for ref in added],
            "note": note,
            "note_short": note if len(note) <= 160 else note[:160].rstrip() + "...",
        }
    return changes


def benchmark_sections(form, template):
    return editor_sections(form, [], labels=section_labels(template))


def make_benchmark_editor(entry, data=None):
    """(form, groups, changes) as ``model_metadata.editor.make_editor`` returns them."""
    import yaml
    from brainscore_core.metadata.benchmarks import (
        COMPANION_LIMITS, COMPANIONS, FIELD_SPECS, HEADLINE, MAX_TAGS, PATH_SETS, TEXT, UNITS,
        companion, has_key,
    )
    from brainscore_core.metadata.contract import get_path
    from brainscore_core.metadata.policy import evidence
    from brainscore_core.metadata.vocabularies import BENCHMARK_TOKENS, OTHER
    from benchmarks.model_metadata.policy import editability

    template = entry["common"]["benchmark_type"]
    order = PATH_SETS[template]
    form = ProposalForm(data)
    fields = {}
    for index, path in enumerate(order):
        _, kind, limit = FIELD_SPECS[path]
        editable, help_text = editability(entry, path, BENCHMARK)
        label = path_label(path)
        sources = list(evidence(entry, path)[1].values())
        parts = {}

        def add(part, field, text):
            key = f"bm_{index}_{part}"
            field.disabled = not editable
            field.help_text = help_text
            field.metadata_path = path
            field.metadata_label = text
            field.metadata_sources = sources if part == "value" else []
            form.fields[key] = field
            parts[part] = key

        value = get_path(entry, path)
        if kind is dict:
            # Data access is maintained by the Brain-Score team; it is shown, never parsed.
            shown = yaml.safe_dump(value, sort_keys=False).strip() if value else ""
            add("value", MetadataText(required=False, initial=shown,
                                      widget=forms.Textarea(attrs={"rows": 3})), label)
            fields[path] = parts
            continue
        maximum = limit if kind is str and limit else TEXT
        choices = []
        if path in BENCHMARK_TOKENS:
            choices = [*BENCHMARK_TOKENS[path], OTHER]
        elif kind is bool:
            choices = ["true", "false"]
        compact = choices or kind is not str or maximum <= HEADLINE
        attrs = {"list": f"id_bm_{index}_value-choices"} if choices else {}
        field = MetadataText(
            required=False, max_length=maximum, initial=as_text(value),
            widget=forms.TextInput(attrs=attrs) if compact else forms.Textarea(attrs={"rows": 2}),
        )
        field.metadata_choices = choices
        add("value", field, label)
        if path in COMPANIONS["description"]:
            add("description", MetadataText(
                required=False, max_length=COMPANION_LIMITS["description"],
                initial=companion(entry, path, "description") or "",
                widget=forms.Textarea(attrs={"rows": 2})), label + " (description)")
        if path in COMPANIONS["unit"]:
            add("unit", forms.ChoiceField(
                required=False, initial=companion(entry, path, "unit") or "",
                choices=[("", "Not documented"), *[(unit, unit) for unit in UNITS]]),
                label + " (unit)")
        if path in COMPANIONS["tags"]:
            tags = companion(entry, path, "tags") or []
            add("tags", MetadataText(
                required=False, max_length=MAX_TAGS * 60, initial=", ".join(tags),
                widget=forms.TextInput()), label + " (tags, separated by commas)")
        fields[path] = parts

    def proposed(path, part):
        text = form.cleaned_data[fields[path][part]]
        if part == "value":
            return parse(FIELD_SPECS[path][1], text)
        if part == "tags":
            words = [word for word in TAG_SPLIT.split(text or "") if word]
            return words or None
        return text or None

    def document_changes():
        if not form.is_valid():
            return None
        updated = deepcopy(entry)
        changed = []
        value_changed = set()
        for path, parts in fields.items():
            if form.fields[parts["value"]].disabled or FIELD_SPECS[path][1] is dict:
                continue
            current = {part: get_path(entry, path) if part == "value" else companion(entry, path, part)
                       for part in parts}
            new = {part: proposed(path, part) for part in parts}
            differs = [part for part in parts if not same(current[part], new[part])]
            if not differs:
                continue
            node, node_path = _parent(updated, path, order)
            name = path.rsplit("/", 1)[1]
            if "value" in differs or not has_key(updated, path):
                _insert(node, node_path, name, new["value"] if "value" in differs else current["value"], order)
            for part in differs:
                if part == "value":
                    continue
                if new[part] is None:
                    node.pop(f"{name}_{part}", None)
                else:
                    _insert(node, node_path, f"{name}_{part}", new[part], order)
            changed.append(path)
            if "value" in differs:
                value_changed.add(path)
        if not changed:
            form.add_error(None, "No metadata values have changed.")
            return None
        add_benchmark_evidence(updated, changed, value_changed, form.cleaned_data)
        return updated, changed

    return form, [], document_changes
