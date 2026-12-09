"""Publish benchmark metadata files of a merged PR (twin of publish_model_metadata_pr)."""
from benchmarks.model_metadata.kinds import BENCHMARK

from .publish_model_metadata_pr import Command as ModelCommand


class Command(ModelCommand):
    help = "Publish validated benchmark metadata authorized by a merged domain-repository PR."
    kind = BENCHMARK
