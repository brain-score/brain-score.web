import re
from importlib import import_module
from pathlib import Path
from unittest import TestCase


MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / 'migrations'


class MaterializedViewMigrationTests(TestCase):
    def test_0017_does_not_use_columns_added_by_later_migrations(self):
        migration = import_module(
            'benchmarks.migrations.0017_adds_materialized_view_contexts'
        )

        self.assertNotIn(
            'data_publicly_available',
            migration.Migration.operations[0].sql,
        )

    def test_latest_snapshot_matches_current_definition(self):
        """0027 snapshot, then the view blocks of 0034, 0036 and 0037, give mv.sql."""
        snapshot = import_module(
            'benchmarks.migrations.0027_refresh_materialized_view_definitions'
        ).Migration.operations[0].sql
        final_context = import_module(
            'benchmarks.migrations.0034_final_model_context_reads_v2_metadata'
        )
        current_sql = (
            MIGRATIONS_DIR.parent / 'sql' / 'mv.sql'
        ).read_text(encoding='utf-8')

        self.assertIn(final_context.REVERSE_SQL, snapshot)
        snapshot = snapshot.replace(final_context.REVERSE_SQL, final_context.FORWARD_SQL)
        reverse, forward = (view_blocks(sql) for sql in benchmark_context_sql())
        self.assertEqual(list(reverse), list(BENCHMARK_CONTEXT.VIEWS))
        self.assertEqual(list(forward), list(BENCHMARK_CONTEXT.VIEWS))
        for view in BENCHMARK_CONTEXT.VIEWS:
            self.assertEqual(snapshot.count(reverse[view]), 1, view)
            snapshot = snapshot.replace(reverse[view], forward[view])
        self.assertEqual(snapshot.count(USER_FIELDS.REVERSE_SQL), 1)
        snapshot = snapshot.replace(USER_FIELDS.REVERSE_SQL, USER_FIELDS.FORWARD_SQL)
        self.assertEqual(snapshot.splitlines(), current_sql.splitlines())

    def test_0037_builds_the_account_columns_from_named_keys_only(self):
        self.assertNotIn('to_jsonb(u', USER_FIELDS.FORWARD_SQL)
        for alias, column in (('u', 'user'), ('u', 'owner'), ('u2', 'submitter')):
            self.assertIn(
                f"CASE WHEN {alias}.id IS NULL THEN NULL ELSE jsonb_build_object(\n"
                f"    'id', {alias}.id, 'display_name', {alias}.display_name, 'email', {alias}.email) END AS \"{column}\",",
                USER_FIELDS.FORWARD_SQL)
        for column in ('password', 'last_login', 'is_superuser', 'is_staff', 'is_active',
                       'is_quota_exempt'):
            self.assertNotIn(column, USER_FIELDS.FORWARD_SQL)

    def test_0037_reverse_restores_the_0036_definition(self):
        _, forward = benchmark_context_sql()
        self.assertIn(USER_FIELDS.REVERSE_SQL, view_blocks(forward)['mv_final_model_context'] + '\n')
        self.assertIn('to_jsonb(u.*) AS "user"', USER_FIELDS.REVERSE_SQL)
        self.assertIn('to_jsonb(u2.*) AS "submitter"', USER_FIELDS.REVERSE_SQL)

    def test_0036_keeps_placeholders_and_drops_v1_joins(self):
        _, forward = benchmark_context_sql()
        context = view_blocks(forward)['mv_final_benchmark_context']
        for column in ('meta_id', 'benchmark_data_meta', 'benchmark_metric_meta',
                       'benchmark_stimuli_meta'):
            self.assertIn(f' AS {column},', context)
        self.assertIn('AS benchmark_metadata', context)
        self.assertIn('LEFT JOIN brainscore_benchmark_metadata bmd', context)
        self.assertNotIn('"fields"', context)
        self.assertNotIn('bmd.fields', context)
        for table in ('brainscore_benchmarkmeta', 'brainscore_benchmark_data_meta',
                      'brainscore_benchmark_metric_meta', 'brainscore_benchmark_stimuli_meta'):
            self.assertNotIn(table, forward)
        self.assertNotIn('meta_id', view_blocks(forward)['mv_model_scores'])
        self.assertNotIn('meta_id', view_blocks(forward)['mv_model_scores_enriched'])

    def test_0036_reverse_restores_the_0034_definitions(self):
        reverse, _ = benchmark_context_sql()
        self.assertIn('LEFT JOIN brainscore_benchmarkmeta bm', reverse)
        self.assertIn('bi.meta_id,', reverse)


BENCHMARK_CONTEXT = import_module('benchmarks.migrations.0036_benchmark_context_reads_v2_metadata')
USER_FIELDS = import_module('benchmarks.migrations.0037_final_model_context_user_fields')


def benchmark_context_sql():
    return BENCHMARK_CONTEXT.REVERSE_SQL, BENCHMARK_CONTEXT.FORWARD_SQL


def view_blocks(sql):
    """View name -> its block in mv.sql form: the DROP line through the end of CREATE."""
    blocks = {}
    for match in re.finditer(r'^DROP MATERIALIZED VIEW IF EXISTS (\w+) CASCADE;\n', sql, re.M):
        name = match.group(1)
        create = sql.index(f'CREATE MATERIALIZED VIEW {name} AS\n', match.end())
        end = re.compile(r';[ \t]*$', re.M).search(sql, create).end()
        blocks[name] = sql[match.start():end]
    return blocks
