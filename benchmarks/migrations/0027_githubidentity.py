from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('benchmarks', '0026_modelmonthlyaggregate_coverage_leaves_added_vs_prev'),
    ]

    operations = [
        migrations.CreateModel(
            name='GitHubIdentity',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('github_user_id', models.BigIntegerField(unique=True)),
                ('login', models.CharField(max_length=255)),
                ('avatar_url', models.URLField(blank=True)),
                ('connected_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('user', models.OneToOneField(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='github_identity',
                    to='benchmarks.user',
                )),
            ],
            options={
                'db_table': 'brainscore_github_identity',
            },
        ),
    ]
