"""One descriptor per metadata document kind.

The publisher, writer and synchronization read the differences between model
and benchmark metadata from here (infrastructure design
``web/metadata/benchmarks/design.md``, section 6.1).
"""

from dataclasses import dataclass, field
from importlib import import_module


@dataclass(frozen=True)
class Kind:
    name: str
    # Key of MODEL_METADATA_REPOSITORIES[domain] that names the plugin root.
    root_key: str
    # Top key of the document and of the table mapping of core ``to_tables``.
    document_key: str
    registry_name: str
    # Core module whose ``to_tables`` builds the rows of this kind.
    core_tables: str
    publication_model: str
    revision_model: str
    publish_lock_id: int
    state_key: str
    view: str
    # A published identifier needs a website row (Model); others are deferred.
    requires_registered_row: bool
    legacy_projection: bool
    # Identifiers may join or leave a published file.
    key_set_may_change: bool
    # A deleted legacy file, or the old path of a renamed legacy file, is skipped.
    legacy_files_may_go: bool
    # Converted legacy files need a complete reviewed bootstrap.
    complete_bootstrap: bool
    # Management commands and settings of this kind.
    publish_command: str
    sync_lock_id: int
    enabled_setting: str
    start_setting: str
    metric_name: str
    # Publication rows: the field that marks a removed identifier, if any.
    removed_field: str = field(default="")

    @property
    def publications(self):
        return getattr(import_module("benchmarks.models"), self.publication_model)

    @property
    def revisions(self):
        return getattr(import_module("benchmarks.models"), self.revision_model)

    @property
    def tables(self):
        """Table name -> (Django model, child ordering keys), as ``catalog.TABLES``."""
        if self.name == "model":
            return import_module("benchmarks.model_metadata.catalog").TABLES
        models = import_module("benchmarks.models")
        return {self.document_key: (models.BenchmarkMetadataRecord, ())}

    def to_tables(self, document):
        return import_module(self.core_tables).to_tables(document)

    def active(self, queryset):
        """Publication rows that are not removed."""
        if self.removed_field:
            return queryset.filter(**{self.removed_field + "__isnull": True})
        return queryset


MODEL = Kind(
    name="model",
    root_key="model_root",
    document_key="models",
    registry_name="model_registry",
    core_tables="brainscore_core.metadata.storage",
    publication_model="ModelMetadataPublication",
    revision_model="ModelMetadataRevision",
    publish_lock_id=67256020,
    state_key="metadata-synchronization-v1",
    view="mv_final_model_context",
    requires_registered_row=True,
    legacy_projection=True,
    key_set_may_change=False,
    legacy_files_may_go=False,
    complete_bootstrap=True,
    publish_command="publish_model_metadata_pr",
    sync_lock_id=67256021,
    enabled_setting="MODEL_METADATA_SYNC_ENABLED",
    start_setting="MODEL_METADATA_SYNC_START_AT",
    metric_name="RunSuccessful",
)

BENCHMARK = Kind(
    name="benchmark",
    root_key="benchmark_root",
    document_key="benchmarks",
    registry_name="benchmark_registry",
    core_tables="brainscore_core.metadata.benchmarks",
    publication_model="BenchmarkMetadataPublication",
    revision_model="BenchmarkMetadataRevision",
    publish_lock_id=67256022,
    state_key="benchmark-metadata-synchronization-v1",
    view="mv_final_benchmark_context",
    requires_registered_row=False,
    legacy_projection=False,
    key_set_may_change=True,
    legacy_files_may_go=True,
    complete_bootstrap=False,
    publish_command="publish_benchmark_metadata_pr",
    sync_lock_id=67256023,
    enabled_setting="BENCHMARK_METADATA_SYNC_ENABLED",
    start_setting="BENCHMARK_METADATA_SYNC_START_AT",
    metric_name="BenchmarkRunSuccessful",
    removed_field="removed_at",
)
