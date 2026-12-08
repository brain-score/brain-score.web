"""Synchronize merged benchmark metadata PRs (twin of sync_model_metadata).

Own switch, start time, worker lock, Redis state key and health metric, so that
the model and the benchmark syncs do not stop each other.
"""
from benchmarks.model_metadata.kinds import BENCHMARK

from .sync_model_metadata import Command as ModelCommand

LOCK_ID = BENCHMARK.sync_lock_id


class Command(ModelCommand):
    help = "Synchronize merged benchmark metadata PRs using the deployed database, App and shared cache."
    kind = BENCHMARK
    lock_id = LOCK_ID
