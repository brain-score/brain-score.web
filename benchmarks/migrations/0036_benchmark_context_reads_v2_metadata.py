"""The benchmark context view reads the v2 benchmark metadata record.

``mv_final_benchmark_context`` loses its three joins on the v1 benchmark
metadata tables and gets the column ``benchmark_metadata``. ``meta_id`` and the
three v1 jsonb columns stay as NULL placeholders, so that the code that is
deployed before this migration keeps working; ``0037`` removes them.
``mv_model_scores`` and ``mv_model_scores_enriched`` lose ``meta_id`` and
``mv_model_scores_json`` loses its dead join on ``brainscore_benchmarkmeta``.

Only the benchmark context and the views that depend on it are recreated (the
SQL files are blocks of ``benchmarks/sql/mv.sql``). The table
``final_agg_scores`` and the other views keep their rows, so the leaderboard
has its scores as soon as the migration commits. Owner, comment, indexes and
grants of each recreated view are kept, as in ``0034``.
"""

from pathlib import Path

from django.db import migrations

SQL_DIR = Path(__file__).resolve().parent / 'sql'
FORWARD_SQL = (SQL_DIR / '0036_benchmark_context.sql').read_text(encoding='utf-8')
REVERSE_SQL = (SQL_DIR / '0036_benchmark_context_reverse.sql').read_text(encoding='utf-8')

# The views that depend on mv_final_benchmark_context, in creation order.
VIEWS = (
    'mv_final_benchmark_context',
    'mv_base_scores',
    'mv_base_scores_fixed_engineering',
    'mv_model_scores',
    'mv_benchmark_minmax',
    'mv_model_scores_enriched',
    'mv_model_scores_json',
    'mv_final_model_context',
)

DEPENDENTS_SQL = """
    WITH RECURSIVE dependents(oid) AS (
        SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relname = 'mv_final_benchmark_context' AND n.nspname = current_schema()
        UNION
        SELECT r.ev_class
        FROM dependents d
        JOIN pg_depend dep ON dep.refobjid = d.oid AND dep.classid = 'pg_rewrite'::regclass
        JOIN pg_rewrite r ON r.oid = dep.objid
        WHERE r.ev_class <> d.oid
    )
    SELECT c.relname, c.relkind FROM dependents d JOIN pg_class c ON c.oid = d.oid
"""


def recreate(definition):
    def run(apps, schema_editor):
        quote = schema_editor.quote_name
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(DEPENDENTS_SQL)
            found = {name: kind for name, kind in cursor.fetchall()}
            unexpected = sorted(name for name, kind in found.items()
                                if name not in VIEWS or kind != 'm')
            if unexpected:
                # CASCADE below must drop only the views that this migration recreates.
                raise RuntimeError('Unexpected dependents of mv_final_benchmark_context: '
                                   + ', '.join(unexpected))
            saved = {}
            for view in VIEWS:
                cursor.execute("""
                    SELECT pg_get_userbyid(c.relowner), obj_description(c.oid)
                    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE c.relname=%s AND n.nspname=current_schema()
                """, [view])
                row = cursor.fetchone()
                if row is None:
                    continue
                cursor.execute(
                    "SELECT indexdef FROM pg_indexes WHERE tablename=%s AND schemaname=current_schema()",
                    [view])
                indexes = [index for (index,) in cursor.fetchall()]
                cursor.execute("""
                    SELECT CASE WHEN a.grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(a.grantee) END,
                           a.privilege_type, a.is_grantable
                    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace,
                         LATERAL aclexplode(c.relacl) a
                    WHERE c.relname=%s AND n.nspname=current_schema()
                """, [view])
                saved[view] = (row, indexes, cursor.fetchall())
            cursor.execute("DROP MATERIALIZED VIEW IF EXISTS mv_final_benchmark_context CASCADE")
            cursor.execute(definition)
            for view, ((owner, comment), indexes, grants) in saved.items():
                for index in indexes:
                    cursor.execute(index)
                for role, privilege, grantable in grants:
                    recipient = "PUBLIC" if role == "PUBLIC" else quote(role)
                    cursor.execute(
                        f"GRANT {privilege} ON {view} TO {recipient}"
                        + (" WITH GRANT OPTION" if grantable else "")
                    )
                if comment:
                    cursor.execute(f"COMMENT ON MATERIALIZED VIEW {view} IS %s", [comment])
                cursor.execute(f"ALTER MATERIALIZED VIEW {view} OWNER TO " + quote(owner))
    return run


class Migration(migrations.Migration):

    dependencies = [
        ('benchmarks', '0035_benchmark_metadata_tables'),
    ]

    operations = [
        migrations.RunPython(recreate(FORWARD_SQL), recreate(REVERSE_SQL)),
    ]
