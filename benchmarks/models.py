from django.contrib.auth.models import AbstractBaseUser
from django.contrib.auth.models import BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.db.models.functions import Coalesce, Lower
from django.utils.translation import gettext_lazy as _
import json


class UserManager(BaseUserManager):
    """
    A custom user manager to deal with emails as unique identifiers for auth
    instead of usernames. The default that's used is "UserManager"
    """

    def _create_user(self, email, password, **extra_fields):
        """
        Creates and saves a User with the given email and password.
        """
        if not email:
            raise ValueError('The Email must be set')
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save()
        return user

    def create_superuser(self, email, password, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('is_active', True)

        if extra_fields.get('is_staff') is not True:
            raise ValueError('Superuser must have is_staff=True.')
        if extra_fields.get('is_superuser') is not True:
            raise ValueError('Superuser must have is_superuser=True.')
        return self._create_user(email, password, **extra_fields)

    def get_by_natural_key(self, username):
        # __iexact is a filter that gives a case-insensitive representation of a field.
        # Permits mismatched casing for usernames.
        case_insensitive_username_field = '{}__iexact'.format(self.model.USERNAME_FIELD)
        return self.get(**{case_insensitive_username_field: username})


class User(AbstractBaseUser, PermissionsMixin):
    email = models.EmailField(unique=True, null=True)
    display_name = models.CharField(max_length=300, null=True)
    is_staff = models.BooleanField(
        _('staff status'),
        default=False,
        help_text=_('Designates whether the user is a staff member.'),
    )
    is_active = models.BooleanField(
        _('active'),
        default=False,
        help_text=_(
            'Designates whether this user should be treated as active.'
            'Unselect this instead of deleting accounts.'
        ),
    )
    is_quota_exempt = models.BooleanField(default=False)  # file upload quota exemption

    USERNAME_FIELD = 'email'
    objects = UserManager()

    def get_full_name(self):
        return self.display_name

    def get_short_name(self):
        return self.display_name

    def natural_key(self):
        return self.email,

    def __repr__(self):
        return generic_repr(self)

    class Meta:
        db_table = 'brainscore_user'


def generic_repr(obj):
    return obj.__class__.__name__ \
           + "[" + ",".join(f"{field}={value}" for field, value in vars(obj).items()) + "]"


class Reference(models.Model):
    author = models.CharField(max_length=300)
    year = models.IntegerField()
    url = models.CharField(max_length=1000, unique=True)
    bibtex = models.TextField()

    def __repr__(self):
        return generic_repr(self)

    class ReferenceManager(models.Manager):
        def get_by_natural_key(self, url):
            return self.get(url=url)

    objects = ReferenceManager()

    class Meta:
        db_table = 'brainscore_reference'


class BenchmarkType(models.Model):
    identifier = models.CharField(max_length=200, primary_key=True)
    domain = models.CharField(max_length=200, default="vision")
    reference = models.ForeignKey(Reference, on_delete=models.PROTECT, null=True)  # null for parents
    order = models.IntegerField(default=999)
    parent = models.ForeignKey("self", null=True, on_delete=models.PROTECT)  # null: average benchmark has no parent
    visible = models.BooleanField(default=False, null=False)
    owner = models.ForeignKey(User, on_delete=models.PROTECT, default=2)  # null for parents

    def __repr__(self):
        return generic_repr(self)

    class Meta:
        db_table = 'brainscore_benchmarktype'


class BenchmarkMeta(models.Model):
    number_of_stimuli = models.IntegerField(null=True)
    number_of_recording_sites = models.IntegerField(null=True)
    recording_sites = models.CharField(max_length=100, null=True)
    behavioral_task = models.CharField(max_length=100, null=True)

    class Meta:
        db_table = 'brainscore_benchmarkmeta'

class BenchmarkStimuliMeta(models.Model):
    num_stimuli = models.IntegerField(null=True, default=None)
    datatype = models.CharField(max_length=100, null=True, default="image")
    stimuli_subtype = models.CharField(max_length=100, null=True, default=None)
    total_size_mb = models.FloatField(null=True, default=None)
    brainscore_link = models.CharField(max_length=200, null=True, default=None)
    extra_notes = models.CharField(max_length=1000, null=True, default=None)

    class Meta:
        db_table = 'brainscore_benchmark_stimuli_meta'


class BenchmarkDataMeta(models.Model):
    benchmark_type = models.CharField(max_length=100, null=True, default=None)
    task = models.CharField(max_length=100, null=True, default=None)
    region = models.CharField(max_length=100, null=True, default=None)
    hemisphere = models.CharField(max_length=100, null=True, default=None)
    num_recording_sites = models.IntegerField(null=True, default=None)
    duration_ms = models.FloatField(null=True, default=None)
    species = models.CharField(max_length=100, null=True, default=None)
    datatype = models.CharField(max_length=100, null=True, default=None)
    num_subjects = models.IntegerField(null=True, default=None)
    pre_processing = models.CharField(max_length=100, null=True, default=None)
    brainscore_link = models.CharField(max_length=200, null=True, default=None)
    extra_notes = models.CharField(max_length=1000, null=True, default=None)
    data_publicly_available = models.BooleanField(default=True, null=False)

    class Meta:
        db_table = 'brainscore_benchmark_data_meta'


class BenchmarkMetricMeta(models.Model):
    type = models.CharField(max_length=100, null=True, default=None)
    reference = models.CharField(max_length=100, null=True, default=None)
    public = models.BooleanField(default=False, null=False)
    brainscore_link = models.CharField(max_length=200, null=True, default=None)
    extra_notes = models.CharField(max_length=1000, null=True, default=None)

    class Meta:
        db_table = 'brainscore_benchmark_metric_meta'

class BenchmarkInstance(models.Model):
    benchmark_type = models.ForeignKey(BenchmarkType, on_delete=models.PROTECT)
    version = models.IntegerField()
    ceiling = models.FloatField(default=0, null=True)
    ceiling_error = models.FloatField(null=True)
    meta = models.ForeignKey(BenchmarkMeta, null=True, on_delete=models.PROTECT)
    stimuli_meta = models.ForeignKey(BenchmarkStimuliMeta, null=True, on_delete=models.SET_NULL)
    data_meta = models.ForeignKey(BenchmarkDataMeta, null=True, on_delete=models.SET_NULL)
    metric_meta = models.ForeignKey(BenchmarkMetricMeta, null=True, on_delete=models.SET_NULL)

    def __repr__(self):
        return generic_repr(self)

    def natural_key(self):
        return self.benchmark_type.identifier, self.version

    class BenchmarkInstanceManager(models.Manager):
        def get_by_natural_key(self, identifier, version):
            return self.get(benchmark_type__identifier=identifier, version=version)

    objects = BenchmarkInstanceManager()

    class Meta:
        unique_together = (('benchmark_type', 'version'),)
        db_table = 'brainscore_benchmarkinstance'


class Submission(models.Model):
    class Status:
        PENDING = 'running'
        SUCCESS = 'successful'
        FAILURE = 'failure'

    submitter = models.ForeignKey(User, on_delete=models.PROTECT)
    timestamp = models.DateTimeField(auto_now_add=True, blank=True)
    model_type = models.CharField(max_length=30, default='BaseModel')
    status = models.CharField(max_length=25, default='unknown')

    # equivalent to ID until language changes were added: (ID 6756)
    jenkins_id = models.IntegerField()

    def __repr__(self):
        return generic_repr(self)

    class Meta:
        db_table = 'brainscore_submission'


class Model(models.Model):
    class Group:
        REFERENCE = 'reference'
        TOP10_2024 = 'top10_2024'
        BEST_NEURAL = 'best_neural'
        BEST_BEHAVIORAL = 'best_behavioral'
        GLOBAL_SCORE = 'global_score'

    id = models.AutoField(primary_key=True)
    name = models.CharField(max_length=200)
    owner = models.ForeignKey(User, on_delete=models.PROTECT)
    reference = models.ForeignKey(Reference, on_delete=models.PROTECT, null=True)  # null for models without publication
    submission = models.ForeignKey(Submission, on_delete=models.PROTECT, null=True)  # null for self-run models
    visual_degrees = models.IntegerField(null=True)  # null during model creation before querying objec
    public = models.BooleanField(default=False)
    competition = models.CharField(max_length=200, default=None, null=True)
    domain = models.CharField(max_length=200, default="vision")
    group = models.CharField(max_length=50, default=None, null=True)

    def __repr__(self):
        return generic_repr(self)

    def natural_key(self):
        return self.name, self.owner.natural_key()

    class ModelManager(models.Manager):
        def get_by_natural_key(self, name, owner=None):
            kwargs = dict(name=name)
            if owner is not None:  # if owner is passed, explicitly use it to link, otherwise try without
                kwargs['owner__email'] = owner
            return self.get(**kwargs)

    objects = ModelManager()

    class Meta:
        db_table = 'brainscore_model'


class ModelMeta(models.Model):
    model = models.OneToOneField(Model, on_delete=models.CASCADE, primary_key=True)
    architecture = models.CharField(max_length=100, null=True, default=None)
    model_family = models.CharField(max_length=100, null=True, default=None)
    total_parameter_count = models.BigIntegerField(null=True, default=None)
    trainable_parameter_count = models.BigIntegerField(null=True, default=None)
    total_layers = models.IntegerField(null=True, default=None)
    trainable_layers = models.IntegerField(null=True, default=None)
    model_size_mb = models.FloatField(null=True, default=None)
    training_dataset = models.CharField(max_length=100, null=True, default=None)
    task_specialization = models.CharField(max_length=100, null=True, default=None)
    brainscore_link = models.CharField(max_length=256, null=True, default=None)
    hugging_face_link = models.CharField(max_length=256, null=True, default=None)
    runnable = models.BooleanField(default=True, null=True)
    extra_notes = models.CharField(max_length=1000, null=True, default=None)

    class Meta:
        db_table = 'brainscore_modelmeta'

class Score(models.Model):
    benchmark = models.ForeignKey(BenchmarkInstance, on_delete=models.PROTECT)
    model = models.ForeignKey(Model, on_delete=models.PROTECT)

    score_raw = models.FloatField(default=0, null=True)
    score_ceiled = models.FloatField(default=0, null=True)
    error = models.FloatField(default=0, null=True)
    start_timestamp = models.DateTimeField(blank=True)
    end_timestamp = models.DateTimeField(auto_now_add=True, blank=True, null=True)
    comment = models.CharField(max_length=1000, null=True)

    def __repr__(self):
        return generic_repr(self)

    def natural_key(self):
        return self.benchmark.natural_key(), self.model.natural_key()

    natural_key.dependencies = ['benchmarks.BenchmarkInstance', 'benchmarks.model']

    class Meta:
        db_table = 'brainscore_score'


class ModelMonthlyAggregate(models.Model):
    """Per-model, per-month aggregate score (e.g. ``average_vision``).

    Long-format table written by the ``recompute_score_trends`` management
    command. ``score`` is computed from the public-benchmark subtree as of
    ``YYYY-MM``-end. Rows exist for every model (public and private); rank
    computation against the public pool happens at read time.
    """
    model = models.ForeignKey(Model, on_delete=models.CASCADE)
    domain = models.CharField(max_length=200, default='vision')
    month = models.CharField(max_length=7)  # 'YYYY-MM'
    score = models.FloatField(null=True)
    # Leaf benchmarks this model newly scored on (vs. prior month), restricted to
    # leaves already counted in the *global* aggregate before this month. Captures
    # the "coverage completion" case where a previously-submitted model's
    # aggregate moves because it finally got scored on existing benchmarks.
    coverage_leaves_added_vs_prev = models.JSONField(default=list)

    class Meta:
        db_table = 'brainscore_model_monthly_aggregate'
        unique_together = (('model', 'domain', 'month'),)
        indexes = [
            models.Index(fields=['domain', 'month']),
        ]


class MonthBenchmarkEdge(models.Model):
    """Leaf benchmarks newly counted in the public aggregate between two months.

    Drives the score-trend hover narrative ("new leaf benchmarks counted in the
    aggregate this month"). One row per consecutive month pair per domain.
    """
    domain = models.CharField(max_length=200, default='vision')
    month_prev = models.CharField(max_length=7)  # 'YYYY-MM'
    month_curr = models.CharField(max_length=7)  # 'YYYY-MM'
    leaf_benchmarks = models.JSONField(default=list)

    class Meta:
        db_table = 'brainscore_month_benchmark_edge'
        unique_together = (('domain', 'month_prev', 'month_curr'),)


class ResourceUsage(models.Model):
    """Per-attempt resource log written by any compute job — not tied to
    scoring. Feeds the memoized-peak tier dispatcher and the failure
    classifier. One row per terminal attempt. ``score`` is an optional FK
    populated only when the job did produce a Brain-Score score; bulk /
    analytics / calibration jobs leave it NULL. ``model_id_str`` /
    ``benchmark_id_str`` are denormalised so a row exists even when no
    ``Model`` / ``BenchmarkInstance`` row does (e.g. first attempt of a
    brand-new submission).
    """

    FAILURE_KINDS = [
        ('OOM', 'OOM'),
        ('DETERMINISTIC', 'DETERMINISTIC'),
        ('TRANSIENT', 'TRANSIENT'),
        ('UNKNOWN', 'UNKNOWN'),
    ]

    score = models.ForeignKey(
        Score, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='resource_usage',
    )
    model_id_str = models.CharField(max_length=128)
    benchmark_id_str = models.CharField(max_length=128)

    batch_job_id = models.CharField(max_length=64, null=True, blank=True)
    batch_queue = models.CharField(max_length=64, null=True, blank=True)
    batch_job_definition = models.CharField(max_length=128, null=True, blank=True)
    ec2_instance_id = models.CharField(max_length=32, null=True, blank=True)
    ec2_instance_type = models.CharField(max_length=32, null=True, blank=True)
    spot = models.BooleanField(null=True, blank=True)
    spot_interrupted = models.BooleanField(default=False)
    tier = models.CharField(max_length=8, null=True, blank=True)

    submitted_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    queue_wait_seconds = models.IntegerField(null=True, blank=True)
    execution_seconds = models.IntegerField(null=True, blank=True)

    cpu_available = models.IntegerField(null=True, blank=True)
    memory_available_gb = models.FloatField(null=True, blank=True)
    num_gpus = models.IntegerField(null=True, blank=True)
    gpu_memory_available_gb = models.FloatField(null=True, blank=True)
    gpu_type = models.CharField(max_length=16, null=True, blank=True)
    disk_available_gb = models.FloatField(null=True, blank=True)

    max_cpu_pct = models.FloatField(null=True, blank=True)
    max_memory_gb = models.FloatField(null=True, blank=True)
    max_gpu_pct = models.FloatField(null=True, blank=True)
    max_gpu_memory_gb = models.FloatField(null=True, blank=True)
    max_disk_used_gb = models.FloatField(null=True, blank=True)

    exit_code = models.IntegerField(null=True, blank=True)
    failure_kind = models.CharField(
        max_length=16, choices=FAILURE_KINDS, null=True, blank=True,
    )
    oom_retry_count = models.IntegerField(default=0)

    preflight_estimate_gb = models.FloatField(null=True, blank=True)
    preflight_formula_type = models.CharField(max_length=32, null=True, blank=True)

    model_plugin_sha = models.CharField(max_length=40, null=True, blank=True)
    benchmark_plugin_sha = models.CharField(max_length=40, null=True, blank=True)
    container_image_digest = models.CharField(max_length=128, null=True, blank=True)

    # Calibrated to match the actual AWS bill (DB estimate × ~2.0 historically).
    # Accounts for: instance hours > container exec hours, EBS overhead, real spot price.
    cost_usd_actual = models.FloatField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    def __repr__(self):
        return generic_repr(self)

    class Meta:
        db_table = 'brainscore_resource_usage'
        indexes = [
            models.Index(fields=['model_id_str', 'benchmark_id_str'],
                         name='ru_model_bench_idx'),
            models.Index(fields=['started_at'], name='ru_started_at_idx'),
            models.Index(fields=['failure_kind'], name='ru_failure_kind_idx',
                         condition=models.Q(failure_kind__isnull=False)),
            models.Index(fields=['batch_job_id'], name='ru_batch_job_idx'),
        ]


class MailingList(models.Model):
    email = models.EmailField(max_length=254)

    indexes = [
        models.Index(fields=['email']),
    ]

class JSONBField(models.JSONField):
    """
    Django's standard JSONField tries to decode JSON "strings" into dicts/lists.
    However, in the materialized view creation, JSONB instead of JSON is used.
    Psycopg2 automatically converts JSONB to python dicts/lists.
    JSONField will lead to a TypeError because it would receive a string instead of
    an already decoded Python object.

    JSONB is also more performant for large datasets (like FinalModelContext)
    """
    def from_db_value(self, value, expression, connection):
        # 1) If DB returned None, just pass it
        if value is None:
            return None

        # 2) If DB gave us dict/list, return as is
        if isinstance(value, (dict, list)):
            return value

        # 3) Otherwise assume it's a JSON string, parse with json.loads
        return json.loads(value)

class FinalBenchmarkContext(models.Model):
    """
    Materialized view for benchmark context.

    This view aggregates benchmark information including hierarchy, metadata, and relationships.
    It replaces the previous _collect_benchmarks() functionality from views/index.py.

    Attributes:
        benchmark_type_id (str): Primary key, unique identifier for the benchmark type (e.g., MajajHong2015.IT-pls, Ferguson2024)
        version (int): Version number of the benchmark
        ceiling (str): Ceiling score for the benchmark
        ceiling_error (float, optional): Error margin for the ceiling score
        children (dict, optional): JSON object containing direct child benchmark identifiers (e.g., ["Ferguson2024llh-value_delta", "Ferguson2024round_f-value_delta", ...])
        parent (dict, optional): JSON object with parent benchmark info including:
            - identifier: Parent benchmark identifier (e.g., "behavior_vision")
            - domain: Domain of parent benchmark (e.g., "vision")
            - reference_id: Reference ID (e.g., "null" for parents)
            - order: Display order (e.g., 2)
            - parent_id: Parent's parent ID (e.g., "average_vision")
            - visible: Visibility status (e.g., True)
            - owner_id: Owner's user ID (e.g., 2)
        visible (bool): Whether the benchmark is visible in the UI
        domain (str): Domain of the benchmark (e.g. 'vision')
        benchmark_url (str): Benchmark reference URL
        benchmark_reference_identifier (str): Reference identifier for the benchmark (e.g., "Ferguson et al., 2024")
        benchmark_bibtex (str): BibTeX citation for the benchmark
        depth (int): Depth in the benchmark hierarchy (e.g., 2)
        number_of_all_children (int): Total number of child benchmarks (e.g., 14)
        overall_order (int): Global ordering of the benchmark
        identifier (str): Unique identifier for the benchmark (e.g., identifier + version; "Ferguson2024_v0")
        short_name (str): Display name for the benchmark (e.g., Ferguson2024)
        benchmark_data_meta (dict, optional): JSON object containing benchmark data metadata
        benchmark_metric_meta (dict, optional): JSON object containing benchmark metric metadata
        benchmark_stimuli_meta (dict, optional): JSON object containing benchmark stimuli metadata
    """
    benchmark_type_id = models.CharField(max_length=255, primary_key=True)
    version = models.IntegerField()
    ceiling = models.CharField(max_length=32)
    ceiling_error = models.FloatField(null=True, blank=True)
    meta_id = models.IntegerField(null=True, blank=True)
    # Children returns a list of direct children of the benchmark else Null
    children = JSONBField(null=True, blank=True)
    # Parent returns a JSON object with the following keys:
    # identifier, domain, reference_id, order, parent_id, visible, owner_id
    parent = JSONBField(null=True, blank=True)
    visible = models.BooleanField(default=True)
    owner_id = models.IntegerField(null=True, blank=True)
    root_parent = models.CharField(max_length=64)
    domain = models.CharField(max_length=64)
    benchmark_url = models.CharField(max_length=255)
    benchmark_reference_identifier = models.CharField(max_length=255)
    benchmark_bibtex = models.TextField()
    depth = models.IntegerField()
    number_of_all_children = models.IntegerField()
    overall_order = models.IntegerField()
    identifier = models.CharField(max_length=255)
    short_name = models.CharField(max_length=255)
    benchmark_id = models.IntegerField(null=True, blank=True)
    # Metadata related fields that returns a JSON object of the above metadata objects.
    # Columns become keys in the JSON object.
    benchmark_data_meta = JSONBField(null=True, blank=True)
    benchmark_metric_meta = JSONBField(null=True, blank=True)
    benchmark_stimuli_meta = JSONBField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'mv_final_benchmark_context'

    @property
    def id(self):
        """Provide an 'id' so that templates using {{ benchmark.id}} still work. Can make chage in db too"""
        return self.benchmark_id

class FinalModelContext(models.Model):
    """
    Materialized view for model context.

    This view aggregations all model-related information including scores, layers, and metadata.
    It replaces the previously used `_collect_models()` method in /views/index.py.

    Attributes:
        model_id (int): Primary key, unique identifier for the model
        name (str): Name of the model
        reference_identifier (str, optional): Reference identifier for the model's publication
        url (str, optional): URL to model details or repository
        domain (str): Domain of the model (e.g. 'vision')
        visual_degrees (int, optional): Visual degrees used in model evaluation
        rank (int): Model's ranking
        user (dict, optional): JSON object containing user info with keys:
            - id: User ID
            - email: User email
            - is_staff: Staff status
            - is_active: Active status
            - last_login: Last login timestamp
            - display_name: User's display name
            - is_superuser: Superuser status
        owner (dict, optional): JSON object with owner information (same structure as user)
        submitter (dict, optional): JSON object with submitter information (same structure as user)
        build_status (str): Current build status of the model
        layers (dict, optional): JSON object containing layer information for IT, V1, V2, V4
        scores (list, optional): JSON array of score objects. Each score contains only essential fields
            - benchmark_type_id (str): Benchmark identifier for lookups (flattened from nested structure)
            - versioned_benchmark_identifier (str): Full identifier with version suffix (e.g., "MajajHong2015.IT-pls_v1")
            - score_ceiled (str): Displayed score value formatted to 3 decimal places
            - error (float, optional): Error margin for uncertainty/error bars
            - end_timestamp (str): Timestamp for wayback machine feature
            - is_complete (int): Data availability flag (0 or 1)

            Note: Fields removed during optimization (computed on-demand or moved client-side):
            - benchmark object (20+ fields) -> use FinalBenchmarkContext for full metadata
            - color -> computed client-side in color-utils.js
            - score_raw, score_ceiled_raw, comment, visual_degrees -> not displayed
            - best, median, rank -> computed on-demand in model detail view
        competition (str, optional): Competition the model is part of
        public (bool): Whether the model is publicly visible
        model_meta (dict, optional): JSON object containing model metadata including (see modelmeta table; attributes become keys)
    """

    model_id = models.IntegerField(primary_key=True)
    name = models.CharField(max_length=255)
    reference_identifier = models.CharField(max_length=255, null=True, blank=True)
    url = models.CharField(max_length=512, null=True, blank=True)
    # User returns a JSON object with the following keys:
    # id, email, is_staff, is_active, last_login, display_name, is_superuser
    user = JSONBField(null=True, blank=True)
    user_id = models.IntegerField(null=True, blank=True)
    # Owner returns a JSON object with the same keys as user
    owner = JSONBField(null=True, blank=True)
    public = models.BooleanField()
    competition = models.CharField(max_length=255, null=True, blank=True)
    domain = models.CharField(max_length=64)
    visual_degrees = models.IntegerField(null=True, blank=True)
    # Layers returns a JSON object with the following keys:
    # IT, V1, V2, V4
    layers = JSONBField(null=True, blank=True)
    rank = models.IntegerField()
    # Scores: JSON array of score objects (optimized Jan 2026). Each score contains:
    # benchmark_type_id, versioned_benchmark_identifier, score_ceiled, error, end_timestamp, is_complete
    # See class docstring for full details and optimization notes.
    scores = JSONBField(null=True, blank=True)
    build_status = models.CharField(max_length=64)
    # Submitter returns a JSON object with the same keys as user
    submitter = JSONBField(null=True, blank=True)
    submission_id = models.IntegerField(null=True, blank=True)
    jenkins_id = models.IntegerField(null=True, blank=True)
    timestamp = models.DateTimeField(null=True, blank=True)
    primary_model_id = models.IntegerField(null=True, blank=True)
    num_secondary_models = models.IntegerField(null=True, blank=True)
    # Model_meta related fields that returns a JSON object of the above metadata objects. 
    # Columns become keys in the JSON object.
    model_meta = JSONBField(null=True, blank=True)
    class Meta:
        managed = False
        db_table = 'mv_final_model_context'

    @property
    def id(self):
        """
        Aliases `model_id` as `id` for compatibility with templates expecting `model.id`.
        """
        return self.model_id

# Not currently used but will be needed for leaderboard views to recompute color scales
class BenchmarkMinMax(models.Model):
    benchmark_identifier = models.CharField(max_length=255, primary_key=True)
    bench_id = models.CharField(max_length=255)
    min_score = models.FloatField()
    max_score = models.FloatField()

    class Meta:
        managed = False
        db_table = 'mv_benchmark_minmax'

class FileUploadTracker(models.Model):
    id = models.AutoField(primary_key=True, serialize=False)
    filename = models.CharField(max_length=1000)
    link = models.CharField(max_length=1000)
    upload_datetime =  models.DateTimeField(auto_now_add=True)
    owner = models.ForeignKey(on_delete=models.PROTECT, to='benchmarks.user')
    plugin_type = models.CharField(max_length=100)
    file_size_bytes = models.BigIntegerField(default=0)
    version_id = models.CharField(max_length=255, null=True)
    domain = models.CharField(max_length=100)

    class Meta:
        db_table = 'brainscore_fileuploadtracker'

class ModelMetadataRecord(models.Model):
    id = models.AutoField(primary_key=True)
    domain = models.CharField(max_length=200, default="vision")
    identifier = models.CharField(max_length=200)
    display_name = models.CharField(max_length=200, null=True, default=None)
    version = models.CharField(max_length=200, null=True, default=None)
    architecture_family = models.CharField(max_length=100, null=True, default=None)
    architecture_description = models.TextField(null=True, default=None)
    parameter_count = models.BigIntegerField(null=True, default=None)
    parameter_count_exact = models.BooleanField(null=True, default=None)
    trainable_layers = models.TextField(null=True, default=None)  # free text, e.g. "all 88 layers"
    recurrent = models.BooleanField(null=True, default=None)
    input_modality = models.CharField(max_length=50, null=True, default=None)
    input_channels = models.IntegerField(null=True, default=None)
    input_height = models.IntegerField(null=True, default=None)
    input_width = models.IntegerField(null=True, default=None)
    visual_degrees = models.FloatField(null=True, default=None)
    visual_degrees_description = models.TextField(null=True, default=None)
    supervision_type = models.CharField(max_length=100, null=True, default=None)
    supervision_description = models.TextField(null=True, default=None)
    interface_description = models.TextField(null=True, default=None)
    preprocessing_description = models.TextField(null=True, default=None)
    training_process = models.TextField(null=True, default=None)
    training_objective = models.TextField(null=True, default=None)
    loss_function = models.TextField(null=True, default=None)
    learning_rate = models.TextField(null=True, default=None)
    batch_size = models.TextField(null=True, default=None)
    input_format = models.TextField(null=True, default=None)
    output_format = models.TextField(null=True, default=None)
    tokenizer = models.TextField(null=True, default=None)
    dataset_summary = models.TextField(null=True, default=None)
    weights_provider = models.CharField(max_length=500, null=True, default=None)
    checkpoint_identifier = models.CharField(max_length=500, null=True, default=None)
    source_url = models.CharField(max_length=1000, null=True, default=None)
    license = models.CharField(max_length=500, null=True, default=None)
    curation_confidence = models.CharField(max_length=50, null=True, default=None)

    def __repr__(self):
        return generic_repr(self)

    class Meta:
        db_table = 'brainscore_model_metadata'
        unique_together = (('domain', 'identifier'),)
        constraints = [
            models.UniqueConstraint(Lower('domain'), Lower('identifier'),
                                    name='metadata_domain_identifier_ci'),
        ]


class ModelMetadataDataset(models.Model):
    record = models.ForeignKey(ModelMetadataRecord, on_delete=models.CASCADE, related_name='datasets')
    ordinal = models.IntegerField()
    dataset_identifier = models.CharField(max_length=200, null=True, default=None)
    dataset_name = models.TextField()
    role = models.CharField(max_length=50)  # e.g. training, fine_tuning, pre_training
    description = models.TextField(null=True, default=None)

    class Meta:
        db_table = 'brainscore_model_metadata_dataset'
        unique_together = (('record', 'ordinal'),)
        ordering = ('ordinal',)


class ModelMetadataIntendedUse(models.Model):
    record = models.ForeignKey(ModelMetadataRecord, on_delete=models.CASCADE, related_name='intended_use')
    category = models.CharField(max_length=50)  # applications | users | limitations | biases
    ordinal = models.IntegerField()
    value = models.TextField()

    class Meta:
        db_table = 'brainscore_model_metadata_intended_use'
        unique_together = (('record', 'category', 'ordinal'),)
        ordering = ('category', 'ordinal')


class ModelMetadataContributor(models.Model):
    record = models.ForeignKey(ModelMetadataRecord, on_delete=models.CASCADE, related_name='contributors')
    kind = models.CharField(max_length=50)  # creators | organizations
    ordinal = models.IntegerField()
    name = models.TextField()

    class Meta:
        db_table = 'brainscore_model_metadata_contributor'
        unique_together = (('record', 'kind', 'ordinal'),)
        ordering = ('kind', 'ordinal')


class ModelMetadataRelationship(models.Model):
    record = models.ForeignKey(ModelMetadataRecord, on_delete=models.CASCADE, related_name='relationships')
    ordinal = models.IntegerField()
    # base model may not have a metadata record (or site model) of its own
    base_identifier = models.CharField(max_length=200, null=True, default=None)
    base_name = models.CharField(max_length=200)
    relationship = models.CharField(max_length=50)  # variant_of | fine_tuned_from | derived_from

    class Meta:
        db_table = 'brainscore_model_metadata_relationship'
        unique_together = (('record', 'ordinal'),)
        ordering = ('ordinal',)


class ModelMetadataAssertion(models.Model):
    record = models.ForeignKey(ModelMetadataRecord, on_delete=models.CASCADE, related_name='assertions')
    path = models.CharField(max_length=200)  # JSON pointer into the v2 schema, e.g. /model/display_name
    status = models.CharField(max_length=20, choices=[
        (value, value) for value in (
            "verified", "probable", "uncertain", "undocumented")
    ])
    source = models.TextField(null=True, default=None)

    class Meta:
        db_table = 'brainscore_model_metadata_assertion'
        unique_together = (('record', 'path'),)


class ModelMetadataPublication(models.Model):
    """Last repository-approved document for one model; written by the publisher."""
    domain = models.CharField(max_length=200)
    identifier = models.CharField(max_length=200)
    repository = models.CharField(max_length=200)
    path = models.CharField(max_length=1000)
    commit_sha = models.CharField(max_length=40)
    blob_sha = models.CharField(max_length=40)
    pull_request = models.PositiveIntegerField()
    document = models.JSONField()
    published_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'brainscore_model_metadata_publication'
        constraints = [models.UniqueConstraint(Lower('domain'), Lower('identifier'), name='metadata_publication_model_ci')]


class ModelMetadataRevision(models.Model):
    """Immutable successful publication audit, including merge attribution."""
    publication = models.ForeignKey(ModelMetadataPublication, on_delete=models.PROTECT, related_name='revisions')
    commit_sha = models.CharField(max_length=40)
    pull_request = models.PositiveIntegerField()
    document = models.JSONField()
    override_reviewer = models.CharField(max_length=100, blank=True)
    reviewer = models.CharField(max_length=100, blank=True)
    merged_by = models.CharField(max_length=100, blank=True)
    published_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'brainscore_model_metadata_revision'
        unique_together = (('publication', 'commit_sha'),)


class BenchmarkMetadataRecord(models.Model):
    """One published benchmark metadata entry; written only by the publisher.

    Joined to ``BenchmarkType`` by text (domain, identifier or score_identifier),
    never by a foreign key. ``fields`` is what core ``benchmarks.to_tables``
    returns for a validated document.
    """
    id = models.BigAutoField(primary_key=True)
    domain = models.CharField(max_length=32)
    identifier = models.CharField(max_length=200)
    score_identifier = models.CharField(max_length=200, null=True, default=None)
    template = models.CharField(max_length=16)
    dataset = models.CharField(max_length=200)
    card_version = models.IntegerField(null=True, default=None)
    summary = models.CharField(max_length=200, blank=True, default="")
    overall_confidence = models.CharField(max_length=16, null=True, default=None)
    has_card = models.BooleanField()
    data_public = models.CharField(max_length=16, null=True, default=None)
    recorded_data_access = models.CharField(max_length=16, null=True, default=None)
    stimulus_access = models.CharField(max_length=16, null=True, default=None)
    brainscore_access = models.CharField(max_length=16, null=True, default=None)
    species = models.CharField(max_length=32, null=True, default=None)
    brain_region = models.CharField(max_length=32, null=True, default=None)
    tasks = models.JSONField(default=list)
    stimulus_count = models.IntegerField(null=True, default=None)
    recording_sites = models.CharField(max_length=200, null=True, default=None)
    fields = models.JSONField()
    updated_at = models.DateTimeField(auto_now=True)

    def __repr__(self):
        return generic_repr(self)

    class Meta:
        db_table = 'brainscore_benchmark_metadata'
        unique_together = (('domain', 'identifier'),)
        constraints = [
            models.UniqueConstraint(Lower('domain'), Lower('identifier'),
                                    name='benchmark_metadata_domain_identifier_ci'),
            models.UniqueConstraint(Lower('domain'), Lower(Coalesce('score_identifier', 'identifier')),
                                    name='benchmark_metadata_score_identifier_ci'),
        ]


class BenchmarkMetadataPublication(models.Model):
    """Last repository-approved entry of one benchmark; written by the publisher.

    A row is never deleted. ``removed_at`` is set when the benchmark leaves its
    file and cleared when it comes back.
    """
    domain = models.CharField(max_length=200)
    identifier = models.CharField(max_length=200)
    repository = models.CharField(max_length=200)
    path = models.CharField(max_length=1000)
    commit_sha = models.CharField(max_length=40)
    blob_sha = models.CharField(max_length=40)
    pull_request = models.PositiveIntegerField()
    document = models.JSONField()
    published_at = models.DateTimeField(auto_now=True)
    removed_at = models.DateTimeField(null=True, default=None)

    class Meta:
        db_table = 'brainscore_benchmark_metadata_publication'
        constraints = [models.UniqueConstraint(Lower('domain'), Lower('identifier'),
                                               name='metadata_publication_benchmark_ci')]


class BenchmarkMetadataRevision(models.Model):
    """Immutable publication audit; ``document`` is null for a removal."""
    publication = models.ForeignKey(BenchmarkMetadataPublication, on_delete=models.PROTECT,
                                    related_name='revisions')
    commit_sha = models.CharField(max_length=40)
    pull_request = models.PositiveIntegerField()
    document = models.JSONField(null=True)
    override_reviewer = models.CharField(max_length=100, blank=True)
    reviewer = models.CharField(max_length=100, blank=True)
    merged_by = models.CharField(max_length=100, blank=True)
    published_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'brainscore_benchmark_metadata_revision'
        unique_together = (('publication', 'commit_sha'),)
