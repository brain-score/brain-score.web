"""The repository file of one benchmark for an edit proposal.

A benchmark ``metadata.yaml`` can hold many benchmarks. A proposal rewrites only
the text of the edited entry; every other entry, its key order, comments and
formatting stay byte for byte. Nothing here imports plugin code or writes to the
database; the file is read from GitHub at the target branch.
"""

import yaml

from benchmarks.model_metadata.github import ProposalError, allowed_path
from benchmarks.model_metadata.kinds import BENCHMARK
from benchmarks.model_metadata.proposal_source import optional_file


def folder_path(config, folder):
    """The metadata file of a folder below the benchmark root; the folder name is checked."""
    from benchmarks.views.metadata_edit import ModelFolderForm

    form = ModelFolderForm({"model_folder": folder})
    if not form.is_valid():
        raise ProposalError("Choose a valid benchmark folder.")
    return config[BENCHMARK.root_key].strip("/") + "/" + form.cleaned_data["model_folder"] + "/metadata.yaml"


def entry_key(document, identifier):
    """The key of ``identifier`` in a benchmark document, as the card joins a record.

    The key itself, or an entry whose ``score_identifier`` is ``identifier``, ignoring
    case; None when the document has no such entry.
    """
    wanted = identifier.lower()
    for key, entry in document["benchmarks"].items():
        if key.lower() == wanted:
            return key
    for key, entry in document["benchmarks"].items():
        if str(entry.get("score_identifier") or "").lower() == wanted:
            return key
    return None


def benchmark_document(github, config, domain, path, identifier):
    """Read a v2 benchmark file at the target branch and find the entry of ``identifier``.

    Returns (document, content, blob, key, path); ``path`` is the ``.yml`` file when only
    that one exists. A missing file, a legacy file or a file
    without the entry is refused: a first entry or a conversion needs maintainer curation.
    """
    from brainscore_core.metadata import load
    from brainscore_core.metadata.contract import read_yaml

    if not allowed_path(config, path, BENCHMARK.root_key):
        raise ProposalError("Select a benchmark folder in the configured repository.")
    repository, branch = config["repository"], config["branch"]
    content, blob = optional_file(github, repository, path, branch)
    folder = path.rsplit("/", 1)[0]
    alternate = folder + ("/metadata.yml" if path.endswith(".yaml") else "/metadata.yaml")
    alternate_content, alternate_blob = optional_file(github, repository, alternate, branch)
    if blob is not None and alternate_blob is not None:
        raise ProposalError("Use the existing metadata file; duplicate YAML files are not allowed.")
    if blob is None and alternate_blob is not None:
        path, content, blob = alternate, alternate_content, alternate_blob
    if blob is None:
        raise ProposalError(
            "This benchmark folder has no metadata file. A first metadata file needs maintainer curation."
        )
    header = read_yaml(content)
    if not isinstance(header, dict) or header.get("schema_version") != "2.0":
        raise ProposalError(
            "The metadata file of this folder uses the legacy format. "
            "Its conversion to Schema v2.0 needs maintainer curation."
        )
    document = load(content, domain)
    if "benchmarks" not in document:
        raise ProposalError("This folder holds model metadata, not benchmark metadata.")
    key = entry_key(document, identifier)
    if key is None:
        raise ProposalError(
            "The metadata file of this folder has no entry for this benchmark. "
            "A new entry needs maintainer curation."
        )
    return document, content, blob, key, path


def _entry_span(text, key):
    """(start, end, column) of the ``benchmarks`` entry ``key`` in a YAML text.

    ``start`` is the first character of the key; ``end`` is the end of the last line
    of the entry's value, before blank lines and comments that follow it.
    """
    root = yaml.compose(text, Loader=yaml.SafeLoader)
    benchmarks = next(value for name, value in root.value if name.value == "benchmarks")
    if not isinstance(benchmarks, yaml.MappingNode) or benchmarks.flow_style:
        raise ValueError("benchmarks is not a block mapping")
    for name, value in benchmarks.value:
        if name.value != key:
            continue
        start, end = name.start_mark.index, value.end_mark.index
        lines = text[start:end].splitlines(keepends=True)
        while len(lines) > 1 and (not lines[-1].strip() or lines[-1].lstrip().startswith("#")):
            lines.pop()
        block = "".join(lines)
        if not block.endswith("\n"):
            block += "\n" if start + len(block) < len(text) else ""
        return start, start + len(block), name.start_mark.column
    raise ValueError("entry not found")


def replace_entry(content, key, candidate, domain):
    """The file text with only the entry ``key`` written from ``candidate``.

    The entry is written by core ``dump`` (the format of the published files), so a
    file in that format changes in the lines of the edit only. Other entries keep
    their bytes, including comments and quoting. If the text cannot be spliced, the
    whole document is written by ``dump``, as the model editor writes it.
    """
    from brainscore_core.metadata import dump, load

    full = dump(candidate)
    try:
        start, end, column = _entry_span(content, key)
        new_start, new_end, new_column = _entry_span(full, key)
        block = full[new_start:new_end]
        if not block.endswith("\n"):
            block += "\n"
        shift = column - new_column
        if shift:
            lines = block.splitlines(keepends=True)
            block = lines[0] + "".join(
                (" " * shift + line if shift > 0 else line[-shift:]) if line.strip() else line
                for line in lines[1:]
            )
        tail = content[end:]
        if end == len(content) and not content.endswith("\n"):
            block = block.rstrip("\n")
        spliced = content[:start] + block + tail
        if load(spliced, domain) == load(full, domain) and list(
            yaml.safe_load(spliced)["benchmarks"]
        ) == list(candidate["benchmarks"]):
            return spliced
    except (ValueError, StopIteration, AttributeError, yaml.YAMLError):
        pass
    return full


def check_file(config, domain, path, before, after):
    """The checks of the PR check ``Metadata v2 source policy`` for one edited file.

    The same core functions that ``brainscore_core.metadata.review --benchmark-root``
    applies to a modified file: the path rule, the schema (``load``) and the protected
    changes of each entry (``cli.changes``, the ``verified_changes`` rule). An editor
    proposal also keeps the set of benchmarks, so it needs no registration change.
    """
    from brainscore_core.metadata import MetadataError, load
    from brainscore_core.metadata.cli import changes

    if not allowed_path(config, path, BENCHMARK.root_key):
        raise MetadataError("The file is not a metadata file below the benchmark root.")
    proposed = load(after, domain)
    current = load(before, domain)
    if "benchmarks" not in proposed or set(proposed["benchmarks"]) != set(current["benchmarks"]):
        raise MetadataError("A proposal cannot add or remove benchmarks.")
    protected = {key: paths for key, paths in changes(current, proposed).items() if paths}
    if protected:
        raise MetadataError(
            "This proposal changes protected metadata: "
            + "; ".join(f"{key}: {', '.join(paths)}" for key, paths in protected.items())
        )
    return proposed
