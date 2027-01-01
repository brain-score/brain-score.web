"""A stand-in for the cache interface that benchmarks.views.landing uses
(benchmarks.home_cache: read_generation, read_payload, write_payload)."""
from unittest.mock import patch


class FakeHomeCache:
    """Cold by default (``cached=None``); ``written`` holds the payload of the last write."""

    def __init__(self, cached=None, generation="generation-1"):
        self.cached = cached
        self.generation = generation
        self.written = None
        self.write_calls = 0
        self._patches = []

    def _read_payload(self, generation):
        return True, self.cached

    def _write_payload(self, generation, payload):
        self.written = payload
        self.write_calls += 1
        return True

    def __enter__(self):
        self._patches = [
            patch("benchmarks.views.landing.read_generation", return_value=(True, self.generation)),
            patch("benchmarks.views.landing.read_payload", side_effect=self._read_payload),
            patch("benchmarks.views.landing.write_payload", side_effect=self._write_payload),
        ]
        for patcher in self._patches:
            patcher.start()
        return self

    def __exit__(self, *exc_info):
        for patcher in reversed(self._patches):
            patcher.stop()
        return False
