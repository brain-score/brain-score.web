"""The account columns of the model context view hold only the keys that the website reads.

``user``, ``owner`` and ``submitter`` of ``mv_final_model_context`` were
``to_jsonb(<user row>)``: every column of ``brainscore_user``, the password hash
included. They become ``jsonb_build_object`` with ``id``, ``display_name`` and
``email``, and stay NULL for a model without an account, as
before. The code reads only these keys, so it works with the view of 0036 and
with this one.

Only ``mv_final_model_context`` is recreated, with the function of ``0034``: it
has no dependent views, and its owner, comment, indexes and grants are kept.
"""

from importlib import import_module
from pathlib import Path

from django.db import migrations

SQL_DIR = Path(__file__).resolve().parent / 'sql'
FORWARD_SQL = (SQL_DIR / '0037_final_model_context.sql').read_text(encoding='utf-8')
REVERSE_SQL = (SQL_DIR / '0037_final_model_context_reverse.sql').read_text(encoding='utf-8')

recreate = import_module('benchmarks.migrations.0034_final_model_context_reads_v2_metadata').recreate


class Migration(migrations.Migration):

    dependencies = [
        ('benchmarks', '0036_benchmark_context_reads_v2_metadata'),
    ]

    operations = [
        migrations.RunPython(recreate(FORWARD_SQL), recreate(REVERSE_SQL)),
    ]
