import json
import logging
import zipfile
import re
import uuid
from typing import Tuple, Union, List
from io import BytesIO, TextIOWrapper
import boto3
import requests
from botocore.exceptions import ClientError
from django.contrib.auth import get_user_model, login, authenticate, update_session_auth_hash, logout
from django.contrib.auth.forms import PasswordChangeForm, PasswordResetForm, SetPasswordForm
from django.contrib.sites.shortcuts import get_current_site
from django.core.exceptions import PermissionDenied
from django.core.mail import EmailMessage
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import render
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode
from django.views import View
from benchmarks.forms import SignupForm, LoginForm, UploadFileForm
from benchmarks.models import GitHubIdentity, Model, BenchmarkInstance, BenchmarkType, FileUploadTracker
from benchmarks.ratelimit import DAILY_LIMIT, check_and_record_upload, get_recent_upload_count
from benchmarks.tokens import account_activation_token
from benchmarks.utils import load_news
from benchmarks.views.leaderboard import get_ag_grid_context
from benchmarks.views.index import get_context
from django.core.files.uploadedfile import InMemoryUploadedFile
from django.conf import settings
from django.db.models import Sum
import os

_logger = logging.getLogger(__name__)

User = get_user_model()


def debug_seed_ratelimit(request):
    """Dev-only endpoint: prime the per-user upload rate-limit counter so the
    rejection UI can be tested without making N real uploads.

    Without this, exercising ``rate_limited.html`` from a browser requires
    pre-loading the runserver's in-process LocMemCache — which the
    ``manage.py shell`` can't reach (separate process, separate cache).
    This view runs IN the runserver's process, so its ``cache.set`` lands
    in the cache the Upload.post handler will actually read.

    Guarded by ``settings.DEBUG`` so it returns 403 in any non-dev
    deployment even if the URL gets included by accident.

    Usage::
        /_debug/ratelimit/seed/?user_id=5&count=5      → fully rate-limited
        /_debug/ratelimit/seed/?user_id=5&count=0      → reset to allowed
        /_debug/ratelimit/seed/                        → seeds caller's own
                                                         user to DAILY_LIMIT
    """
    from django.core.cache import cache
    from django.http import HttpResponse, HttpResponseForbidden
    from benchmarks.ratelimit import _cache_key, DAILY_LIMIT, DAILY_WINDOW_SEC
    if not settings.DEBUG:
        return HttpResponseForbidden("disabled outside DEBUG")
    try:
        user_id = int(request.GET.get("user_id", request.user.id))
        count = int(request.GET.get("count", DAILY_LIMIT))
    except (TypeError, ValueError):
        return HttpResponse("user_id and count must be integers", status=400)
    if count <= 0:
        cache.delete(_cache_key(user_id, "day"))
        return HttpResponse(f"cleared rate-limit for user_id={user_id}")
    cache.set(_cache_key(user_id, "day"), count, DAILY_WINDOW_SEC)
    return HttpResponse(
        f"primed rate-limit for user_id={user_id} count={count} (limit={DAILY_LIMIT})"
    )

PLUGIN_LIMIT = 1  # used to limit the amount of plugins that can be submitted at once by a user


class Activate(View):

    def get(self, request, uidb64, token):
        try:
            uid = force_str(urlsafe_base64_decode(uidb64))
            user = User.objects.get(pk=uid)
        except(TypeError, ValueError, OverflowError, User.DoesNotExist):
            user = None

        if user is not None and account_activation_token.check_token(user, token):
            # activate user and login:
            user.is_active = True
            user.save()
            login(request, user, backend='django.contrib.auth.backends.ModelBackend')
            return HttpResponseRedirect(f'../../../profile/')

        else:
            return HttpResponse('Activation link is invalid!')

    def post(self, request):
        form = PasswordChangeForm(request.user, request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)  # Important, to update the session with the new password
            return HttpResponse('Password changed successfully')


class Signup(View):
    def get(self, request):
        form = SignupForm()
        return render(request, 'benchmarks/signup.html', {'form': form})

    def post(self, request):
        form = SignupForm(request.POST)
        if form.is_valid():
            # Create an inactive user with no password:
            user = form.save()
            user.is_active = False
            to_email = form.cleaned_data.get('email')
            user.save()

            # Send an email to the user with the token:
            current_site = get_current_site(request)
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            token = account_activation_token.make_token(user)

            activation_link = f"https://{current_site}/activate/{uid}/{token}"
            message_suffix = (f"Please click or paste the following link to activate your account:\n"
                              f"{activation_link}\n\n"
                              f"If you encounter any trouble, please reach out to Kartik (kpradeep@mit.edu)."
                              f"Thanks,\n"
                              f"The Brain-Score Team")
            # if indirect signup via PR, provide additional context:
            if "is_from_pr" in request.POST:
                message = (f"Hello!\n"
                           f"We have received your pull request via GitHub for a Brain-Score plugin.\n\n"
                           f"We did not find a Brain-Score account associated with your GitHub email {to_email}, "
                           f"so we created one for you. "
                           f"Your temporary password is {form.cleaned_data.get('password1')}, "
                           f"please reset it after activating you account."
                           f"\n\n{message_suffix}")
            # regular signup via website form
            else:
                message = (f"Hello!\n"
                           f"Thanks for signing up with Brain-Score."
                           f"\n\n{message_suffix}")
            mail_subject = 'Activate your Brain-Score Account'
            email = EmailMessage(mail_subject, message, to=[to_email])
            email.send()
            context = {"activation_email": True, "password_email": False, 'form': LoginForm}
            return render(request, 'benchmarks/login.html', context)
        elif form.errors:
            context = {'form': form}
            return render(request, 'benchmarks/signup.html', context)
        else:
            context = {'form': LoginForm, "domains": ["vision", "language"]}
            return render(request, 'benchmarks/central_profile.html', context)


class Login(View):
    def get(self, request):
        return render(request, 'benchmarks/login.html', {'form': LoginForm})

    def post(self, request):
        user = authenticate(request, username=request.POST['username'], password=request.POST['password'])
        if user is not None:
            login(request, user)
            return render(request, 'benchmarks/profile.html')
        else:
            context = {"Incorrect": True, 'form': LoginForm}
            return render(request, 'benchmarks/login.html', context)


class LandingPage(View):
    def get(self, request):
        news = load_news()
        return render(request, 'benchmarks/landing_page.html', {'news_items': news})


class Logout(View):
    domain = None

    def get(self, request):
        logout(request)
        return HttpResponseRedirect('../')


class Landing(View):

    def get(self, request):
        return render(request, 'benchmarks/landing_page.html')


class Sponsors(View):

    def get(self, request):
        return render(request, 'benchmarks/sponsors.html')


class Faq(View):

    def get(self, request):
        return render(request, 'benchmarks/faq.html')


class Tutorials(View):
    tutorial_type = None
    plugin = None

    def get(self, request):
        context = {}
        
        # Add search data for benchmark tutorials
        if self.plugin == 'benchmarks' and self.tutorial_type == 'benchmarks':
            from . import tutorials
            import json
            benchmark_tutorials = tutorials.load_benchmark_tutorials()
            search_data = []
            for t in benchmark_tutorials:
                search_data.append({
                    'slug': t.slug,
                    'title': t.title,
                    'description': t.description,
                    'url': t.get_absolute_url(),
                    'searchable': t.searchable_content
                })
            context['search_data'] = json.dumps(search_data)
        
        if self.plugin is not None:
            return render(request, f'benchmarks/tutorials/{self.plugin}/{self.tutorial_type}.html', context)
        else:
            return render(request, f'benchmarks/tutorials/{self.tutorial_type}.html', context)


class LargeFileUpload(View):
    plugin = None

    def get(self, request):
        if request.user.is_anonymous:
            return HttpResponseRedirect(f'../')
        return render(request, f'benchmarks/large_file_upload.html')

    def post(self, request):

        MAX_BYTES = 5 * (1024 ** 3)
        EXEMPT_EMAILS = []  # list of users we want exempt (besides superusers) from 5GB limit,

        # Expecting the client to send file_name and file_type, e.g. via AJAX
        plugin_type = request.POST.get("bucket_choice")
        file_name = request.POST.get("file_name")
        user_id = request.user.id if request.user.is_authenticated else 2  # default to Brain-Score team
        owner = request.user if request.user.is_authenticated else User.objects.get(pk=2)
        file_type = request.POST.get("file_type") or "application/octet-stream"
        file_size_bytes = int(request.POST.get('file_size_bytes', 0))  # upload time file size for quota
        domain = request.POST.get("domain")


        if not file_name:
            return JsonResponse({'error': 'Missing file information'}, status=400)

        # sum all prior uploads
        total_used = FileUploadTracker.objects.filter(owner=owner) \
                         .aggregate(total=Sum('file_size_bytes'))['total'] or 0

        is_exempt = (request.user.is_superuser or request.user.is_quota_exempt) if request.user.is_authenticated else False
        if not is_exempt and (total_used + file_size_bytes > MAX_BYTES):
            return JsonResponse({
                'error': f'You have exceeded your {round(MAX_BYTES / (1024 ** 3), 3)} GB quota. Please contact the Brain-Score team.'
            }, status=400)

        # Initialize the boto3 S3 client using the default credentials
        s3_client = boto3.client('s3', region_name=settings.REGION_NAME,
                                 endpoint_url="https://s3.us-east-2.amazonaws.com")

        # Create a unique object key; here we simply use a folder and the original file name
        object_key = f"brainscore-{domain}/{plugin_type}/user_{user_id}/{file_name}"

        try:
            # Generate a presigned POST that allows a form upload directly to S3.
            presigned_post = s3_client.generate_presigned_post(
                Bucket="brainscore-storage",
                Key=object_key,
                Fields={
                    "Content-Type": file_type,
                    "x-amz-acl": "public-read"  # use "x-amz-acl" instead of "acl"
                },
                Conditions=[
                    {"Content-Type": file_type},
                    {"x-amz-acl": "public-read"}
                ],
                ExpiresIn=3600
            )
        except Exception as e:
            # In case there is any issue generating the presigned POST, return an error.
            return JsonResponse({'error': f"Error generating presigned POST: {str(e)}"}, status=500)

        public_url = (
            f"https://brainscore-storage.s3.{settings.REGION_NAME}.amazonaws.com/"
            f"{object_key}"
        )

        # Return the URL and the required form fields, plus the object key for reference.
        return JsonResponse({
            'url': presigned_post['url'],
            'fields': presigned_post['fields'],
            'key': object_key,
            "file_size_bytes": file_size_bytes,
            'domain': domain,
        })

class FinalizeUpload(View):
    def post(self, request):
        object_key = request.POST.get('object_key')
        bucket = "brainscore-storage"
        s3 = boto3.client('s3', region_name=settings.REGION_NAME)

        # List versions and pick the latest
        versions = s3.list_object_versions(Bucket=bucket, Prefix=object_key).get('Versions', [])
        latest = next((v for v in versions
                         if v['Key']==object_key and v['IsLatest']), None)
        if not latest:
            return JsonResponse({'error':'version not found'}, status=500)

        version_id = latest['VersionId']
        public_url = (
          f"https://{bucket}.s3.{settings.REGION_NAME}.amazonaws.com/"
          f"{object_key}?versionId={version_id}"
        )

        # Record it in the DB
        FileUploadTracker.objects.create(
            filename = object_key.rsplit('/',1)[-1],
            link = public_url,
            owner = request.user,
            plugin_type = request.POST.get('plugin_type'),
            version_id = version_id,
            file_size_bytes = int(request.POST.get('file_size_bytes', 0)),
            domain = request.POST.get('domain'),
        )

        return JsonResponse({
            'version_id': version_id,
            'public_url': public_url
        })


def get_github_submission_attribution(user):
    identity = GitHubIdentity.objects.filter(user=user).values(
        'github_user_id',
        'login',
    ).first()
    if not identity:
        return {}
    return {
        'github_user_id': identity['github_user_id'],
        'github_login': identity['login'],
    }


class Upload(View):
    domain = None

    def get(self, request):
        assert self.domain is not None
        if request.user.is_anonymous:
            return HttpResponseRedirect(f'../profile/{self.domain}')
        form = UploadFileForm()
        if self.domain == 'language':
            form.fields['model_size'].required = True
        return render(request, 'benchmarks/upload.html',
                      {'form': form, 'domain': self.domain, 'formatted': self.domain.capitalize()})

    def post(self, request):
        assert self.domain is not None
        form = UploadFileForm(request.POST, request.FILES)
        if self.domain == 'language':
            form.fields['model_size'].required = True
        if not form.is_valid():
            return render(request, 'benchmarks/upload.html',
                          {'form': form, 'domain': self.domain, 'formatted': self.domain.capitalize()})

        user_instance = User.objects.get_by_natural_key(request.user.email)

        # Per-user upload rate limit. Superusers bypass so admin testing /
        # backfills aren't blocked. The check runs BEFORE zip validation
        # (which is cheap) and BEFORE the Jenkins POST (which schedules
        # real Batch compute) so a rate-limited user pays no infra cost.
        # Validation failures DON'T consume quota — they're caught above by
        # `form.is_valid()` and never reach this point.
        if not request.user.is_superuser:
            allowed, reason = check_and_record_upload(user_instance.id)
            if not allowed:
                return render(request, 'benchmarks/rate_limited.html', {
                    'domain': self.domain,
                    'formatted': self.domain.capitalize(),
                    'reason': reason,
                    'limit': DAILY_LIMIT,
                })

        # parse directory tree, return new html page if not valid:
        is_zip_valid, error = validate_zip(form.files.get('zip_file'))
        submission_is_original, submission_data = is_submission_original_and_under_plugin_limit(
            file=form.files.get('zip_file'), submitter=user_instance)
        request.FILES['zip_file'].seek(0)  # reset file pointer
        if not is_zip_valid:
            return render(request, 'benchmarks/invalid_zip.html', {'error': error, "domain": self.domain})
        if not submission_is_original:  # also checks for amount of unique identifiers
            plugin, identifier = submission_data

            if plugin == 'too_many_identifiers':
                return render(request, 'benchmarks/invalid_zip.html', {'error': identifier, "domain": self.domain})
            
            if plugin == 'invalid_identifier':
                return render(request, 'benchmarks/invalid_zip.html', {'error': identifier, "domain": self.domain})

            # ensure the user is not accidentally submitting the tutorial model
            page = "tutorial" if identifier == "resnet50_tutorial" else "already"

            return render(request, f'benchmarks/{page}_submitted.html',
                          {'plugin': plugin, 'identifier': identifier, "domain": self.domain})

        model_size = request.POST.get('model_size', '') if self.domain == 'language' else ''

        json_info = {
            "model_type": request.POST['model_type'] if "model_type" in form.base_fields else "BrainModel",
            "user_id": user_instance.id,
            "public": str('public' in request.POST),
            "competition": 'cosyne2022' if 'competition' in request.POST and request.POST['competition'] else None,
            "domain": self.domain,
            "model_size": model_size,
        }
        json_info.update(get_github_submission_attribution(user_instance))

        config_bytes = json.dumps(json_info).encode('utf-8')

        _logger.debug(request.user.get_full_name())
        _logger.debug(f"request user: {request.user.get_full_name()}")

        # submit to jenkins
        jenkins_url = "http://www.brain-score-jenkins.com:8080"
        auth = get_secret("brainscore-website_jenkins_access_aws")
        auth = (auth['user'], auth['password'])
        request_url = f"{jenkins_url}/job/web/job/create_github_pr/buildWithParameters" \
                      f"?TOKEN=trigger2scoreAmodel" \
                      f"&email={request.user.email}"
        _logger.debug(f"request_url: {request_url}")
        params = {
            "submission.zip": request.FILES['zip_file'],
            'submission.config': ('submission.config', BytesIO(config_bytes)),
        }
        response = requests.post(request_url, files=params, auth=auth)
        _logger.debug(f"response: {response}")

        # update frontend
        response.raise_for_status()
        _logger.debug("Job triggered successfully")
        return render(request, 'benchmarks/success.html', {"domain": self.domain})


def is_submission_original_and_under_plugin_limit(file, submitter: User) -> Tuple[bool, Union[None, List[str]]]:
    """
    First, checks if the submission is below the max allowed plugin submission limit.
    If so, checks that the identifiers present within the submission are original.
    """
    # metrics and data need to be added into the DB at some point as Tables (?), with integration of BrainIO
    # Right now, they will be checked against BenchmarkType entries in Zip Parsing
    plugin_db_mapping = {"models": Model, "benchmarks": BenchmarkType, "data": BenchmarkType, "metrics": BenchmarkType}

    with zipfile.ZipFile(file, mode="r") as archive:
        namelist = archive.infolist()
        plugins = plugins_exist(namelist)[1]

        # grab identifiers from inits of all plugins
        plugin_identifiers = extract_identifiers(archive)
        
        # validate that no identifiers contain hyphens
        hyphen_valid, hyphen_error = validate_identifiers_no_hyphens(plugin_identifiers)
        if not hyphen_valid:
            return False, ["invalid_identifier", hyphen_error]
        
        under_plugin_limit = under_identifier_limit(plugin_identifiers)
        if not under_plugin_limit:
            return False, ["too_many_identifiers",
                           f"Exceeded the maximum limit of {PLUGIN_LIMIT} unique identifiers across all plugins."]

        # for each plugin submitted, make sure that the identifier does not exist already:
        for plugin in plugins:
            plugin_directory_names = plugin_has_instances(namelist, plugin)[1]
            db_table = plugin_db_mapping[plugin]

            # Determine the lookup field name based on the plugin type
            field_name = 'name' if plugin == "models" else 'identifier'

            # plugin_name corresponds to the directory name, plugin_identifier corresponds to actual identifiers from inits
            all_plugin_ids = plugin_directory_names + list(plugin_identifiers[plugin])
            for plugin_name_or_identifier in all_plugin_ids:
                query_filter = {field_name: plugin_name_or_identifier}

                # check for tutorial
                if "resnet50_tutorial" in plugin_name_or_identifier:
                    return False, [plugin, plugin_name_or_identifier]

                # check if an entry with the given identifier exists
                if db_table.objects.filter(**query_filter).exists():
                    return False, [plugin, plugin_name_or_identifier]

                    # CURRENTLY DISABLED PENDING MODEL VERSIONING
                    # owner_obj = db_table.objects.filter(**query_filter).first()
                    # owner_id = getattr(owner_obj, 'owner_id', None) or getattr(owner_obj, 'owner').id
                    #
                    # # check to see if the submitter is the owner (or superuser)
                    # if owner_id != submitter.id and not submitter.is_superuser:
                    #     return False, [plugin, plugin_name_or_identifier]
                    # # else, versioning will occur here

    return True, []  # Passes all checks, then the submission is original -> good to go


def validate_zip(file: InMemoryUploadedFile) -> Tuple[bool, str]:
    """
    Validates the structure of a zip file. Checks for the existence of required plugins
    and their instances, and verifies that each instance contains specific files.

    :param file: Path to the zip file.
    :return: Tuple containing a boolean for success and an error message if any.
    """

    # check if file is above 50MB. If so reject and ask users to contact Brain-Score team
    file_size_mb = file.size / (1024 * 1024)  # Convert bytes to megabytes
    if file_size_mb > 50:
        return False, "Your zip file size cannot be greater than 50MB. Are you trying to submit weights with your model? " \
                      "If so, please contact the Brain-Score team and we can assist you in hosting your model " \
                      "weights elsewhere."
    with zipfile.ZipFile(file, mode="r") as archive:
        namelist = archive.infolist()

        # Check for spaces in file names
        for item in namelist:
            if ' ' in item.filename:
                return False, f"File '{item.filename}' contains spaces. Please remove spaces from all file names."

            # Check for metadata files
            filename = item.filename.lower()
            if filename.endswith('metadata.yaml') or filename.endswith('metadata.yml'):
                return False, f"We currently do not support user-contributed metadata files. Please remove the metadata.yaml/metadata.yml files from your submission. Brain-Score will populate metadata fields for you."

        root = namelist[0]
        has_plugin, submitted_plugins = plugins_exist(namelist)
        if not has_plugin:  # checks for at least one plugin
            return False, (f"\nPlease make sure your {root.filename} folder contains at least one of the "
                           "following valid plugin folders: [models, benchmarks, data, metrics].")

        plugin_instance_dict = {plugin: plugin_has_instances(namelist, plugin)[1] for plugin in submitted_plugins}
        if all(not instances for instances in plugin_instance_dict.values()):
            folder_names = list(plugin_instance_dict.keys())
            if len(folder_names) == 1:
                return False, f"\nYour {folder_names[0]} folder is empty."
            else:
                return False, f"\nYour {', '.join(folder_names)} folders are empty."

        for instances in plugin_instance_dict.values():
            for instance in instances:
                has_files, _, broken_instance = instance_has_files(namelist, [instance])
                if not has_files:
                    return False, f"\nYour {broken_instance} folder must contain both required Python files:" \
                                  f" __init__.py and test.py."

        return True, ""


def plugins_exist(namelist: List[zipfile.ZipInfo]) -> Tuple[bool, List[str]]:
    """
    Checks if at least one acceptable plugin exists in the zip file.

    :param namelist: List of ZipInfo objects from the zip file.
    :return: Tuple of boolean indicating existence and list of found plugins.
    """
    acceptable_plugins = {"models", "benchmarks", "data", "metrics"}
    plugins = {file.filename.split("/")[1].lower() for file in namelist if _is_plugin_path(file.filename)}
    valid_plugins = list(plugins & acceptable_plugins)
    return bool(valid_plugins), valid_plugins


def plugin_has_instances(namelist: List[zipfile.ZipInfo], plugin: str) -> Tuple[bool, List[str]]:
    """
    Determines if a plugin has associated instances.

    :param namelist: List of ZipInfo objects from the zip file.
    :param plugin: The plugin name to check.
    :return: Tuple of boolean indicating existence and list of instances.
    """
    # Filter filenames that represent plugin instances
    instances = [file.filename for file in namelist if file.filename.endswith("/")
                 and file.filename.count("/") == 3
                 and file.filename.split("/")[1] == plugin]

    # Extract instance names
    instances_list = [instance.split("/")[2] for instance in instances]
    return bool(instances_list), instances_list


def instance_has_files(namelist: List[zipfile.ZipInfo], instances: List[str]) -> Tuple[bool, List[List[str]], str]:
    """
    Checks if each instance has required files (__init__.py and test.py).

    :param namelist: List of ZipInfo objects from the zip file.
    :param instances: List of instance names to check.
    :return: Tuple of boolean indicating success, list of files, and the name of a broken instance if any.
    """
    required_files = {"__init__.py", "test.py"}
    all_files = []

    for instance in instances:
        files = {file.filename.split("/")[-1] for file in namelist if file.filename.split("/")[-2] == instance}
        all_files.append(list(files))
        if not required_files.issubset(files):
            return False, [], instance

    return True, all_files, ''


def _is_plugin_path(path: str) -> bool:
    """
    Helper function to check if a path corresponds to a plugin.
    """
    return path.endswith("/") and path.count("/") == 2


def _is_instance_path(path: str, plugin: str) -> bool:
    """
    Helper function to check if a path corresponds to an instance of a plugin.
    """
    parts = path.split("/")
    return len(parts) > 2 and parts[1] == plugin and path.endswith("/")


def extract_identifiers(zip_ref):
    # define patterns for each plugin type (data and metrics to be added later)
    possible_plugins = ["models", "benchmarks", "data", "metrics"]
    registry_patterns = {
        "models": re.compile(r"model_registry\['(.+?)'\]"),
        "benchmarks": re.compile(r"benchmark_registry\['(.+?)'\]"),
        "data": re.compile(r"data_registry\['(.+?)'\]"),
        "metrics": re.compile(r"metric_registry\['(.+?)'\]"),
    }

    # dictionary to hold identifiers for each plugin type found
    identifiers = {plugin: set() for plugin in possible_plugins}

    for file_info in zip_ref.infolist():
        path_segments = file_info.filename.split('/')
        # ensure the path has 4 segments [zip root, plugin, plugin_name, __init__.py]
        if len(path_segments) == 4 and path_segments[1] in possible_plugins and path_segments[-1] == '__init__.py':
            plugin = path_segments[1]
            with zip_ref.open(file_info) as file:
                # extract identifier pattern matches
                for line in TextIOWrapper(file, encoding='utf-8'):
                    line_code = line.split('#', 1)[0].strip()  # ignore both inline and own line comments
                    pattern = registry_patterns.get(plugin)
                    if pattern:
                        matches = pattern.findall(line_code)
                        identifiers[plugin].update(matches)

    return identifiers


def validate_identifiers_no_hyphens(identifier_dict):
    """
    Validates that no identifiers contain hyphens, which will cause scoring issues.
    
    :param identifier_dict: Dictionary with plugin types as keys and sets of identifiers as values
    :return: Tuple of (is_valid, error_message)
    """
    for plugin, identifiers in identifier_dict.items():
        for identifier in identifiers:
            if '-' in identifier:
                return False, f"Model name '{identifier}' in {plugin} plugin contains hyphens. Please use underscores instead of hyphens in model names."
    
    return True, ""


def under_identifier_limit(identifier_dict):
    """
    Ensures that the amount of plugins in the provided dictionary remains under the max plugin submission limit.
    """
    total_identifiers = sum(len(identifiers) for identifiers in identifier_dict.values())
    return total_identifiers <= PLUGIN_LIMIT


def collect_models_benchmarks(request):
    assert request.method == 'POST'

    _logger.debug(f"request user: {request.user.get_full_name()}")
    model_ids = []
    model_names = []
    benchmarks = []
    for key, value in request.POST.items():
        if key.startswith('model_selection_'):
            # value in this case is the model id
            model = Model.objects.get(id=value)  # get model instance uniquely referenced with the id
            verify_user_model_access(user=request.user, model=model)
            model_names.append(model.name)
            model_ids.append(model.id)
        elif key.startswith('benchmark_selection_'):
            # value is benchmark_type_id (un-versioned)
            benchmarks.append(value)
    return model_ids, model_names, benchmarks


def submit_to_jenkins(request, domain, model_name, benchmarks=None):
    # submit to jenkins
    jenkins_url = "http://www.brain-score-jenkins.com:8080"
    auth = get_secret("brainscore-website_jenkins_access_aws")
    auth = (auth['user'], auth['password'])

    benchmark_string = '%20'.join(benchmarks)
    request_url = f"{jenkins_url}/job/score_plugins/buildWithParameters" \
                  f"?TOKEN=trigger2scoreAmodel" \
                  f"&user_id={request.user.id}" \
                  f"&email={request.user.email}" \
                  f"&new_benchmarks={benchmark_string}" \
                  f"&new_models={model_name}" \
                  f"&domain={domain}" \
                  f"&specified_only=True"
    _logger.debug(f"request_url: {request_url}")

    params = {'submission.config': open('result.json', 'rb')}
    response = requests.post(request_url, files=params, auth=auth)
    _logger.debug(f"response: {response}")

    # update frontend
    response.raise_for_status()
    _logger.debug("Job triggered successfully")


# CURRENTLY DISABLED PENDING MODEL VERSIONING
def resubmit(request, domain: str):
    return render(request, 'benchmarks/submission_error.html',
                  {'error': "Brain-Score is not currently accepting model resubmissions."})

    # model_ids, model_names, benchmarks = collect_models_benchmarks(request)
    # model_id_name_dict = dict(zip(model_ids, model_names))
    #
    # if len(model_ids) == 0 or len(benchmarks) == 0:
    #     return render(request, 'benchmarks/submission_error.html', {'error': "No model ids and benchmarks found"})
    #
    # for model_id, model_name in model_id_name_dict.items():
    #     json_info = {
    #         "domain": domain,
    #         "user_id": request.user.id,
    #         "model_ids": [model_id],
    #     }
    #     with open('result.json', 'w') as fp:
    #         json.dump(json_info, fp)
    #     submit_to_jenkins(request, domain, model_name, benchmarks)
    # return render(request, 'benchmarks/success.html', {"domain": domain})


class DisplayName(View):

    def post(self, request):
        user_instance = User.objects.get_by_natural_key(request.user.email)
        user_instance.display_name = request.POST['display_name']
        user_instance.save()
        return HttpResponseRedirect(f'../../profile/')


# intermediary account page: uniform across all Brain-Score domains.
class ProfileAccount(View):

    def get(self, request):
        if request.user.is_anonymous:
            return render(request, 'benchmarks/login.html', {'form': LoginForm})
        else:
            # Fetch all uploads by this user
            files_submitted = FileUploadTracker.objects.filter(
                owner=request.user
            ).order_by('-upload_datetime')

            total_size_used = files_submitted.aggregate(total=Sum('file_size_bytes'))['total'] or 0

            context = {
                "domains": ["vision", "language"],
                "files_submitted": files_submitted,
                "total_used_gb": round(total_size_used / 1024**3, 3),
                'quota_gb': 5.0,
                'github_identity': GitHubIdentity.objects.filter(user=request.user).first(),
                "domain": "vision"}  # Default domain for navigation links
            return render(request, 'benchmarks/central_profile.html', context)

    def post(self, request):
        username = request.POST['username']
        User = get_user_model()

        try:
            user = User.objects.get(email=username)
            if not user.is_active:  # quick check to make sure user is active
                context = {"user_email": username}
                return render(request, 'benchmarks/inactive_account.html', context)
        except User.DoesNotExist:
            context = {"Incorrect": True, 'form': LoginForm, "domains": ["vision", "language"]}
            return render(request, 'benchmarks/login.html', context)
        user = authenticate(request, username=username, password=request.POST['password'])
        if user is not None:
            login(request, user)

            # quota logic duplicated for first time load
            files_submitted = FileUploadTracker.objects.filter(
                owner=request.user
            ).order_by('-upload_datetime')

            total_size_used = files_submitted.aggregate(
                total=Sum('file_size_bytes')
            )['total'] or 0

            context = {
                "domains": ["vision", "language"],
                "files_submitted": files_submitted,
                "total_used_gb": round(total_size_used / 1024 ** 3, 3),
                'quota_gb': 5.0,
                'github_identity': GitHubIdentity.objects.filter(user=request.user).first(),
            }
            return render(request, 'benchmarks/central_profile.html', context)
        else:
            context = {"Incorrect": True, 'form': LoginForm, "domains": ["vision", "language"]}
            return render(request, 'benchmarks/login.html', context)


class Profile(View):
    domain = None

    def get(self, request):
        if request.user.is_anonymous:
            return render(request, 'benchmarks/login.html',
                          {'form': LoginForm, "domain": self.domain, 'formatted': self.domain.capitalize()})
        else:
            # Lightweight profile shell - no heavy leaderboard data
            base_context = get_context(request.user, domain=self.domain)
            
            # Only include essential context for the shell
            context = {
                "user": request.user,
                "domain": self.domain,
                "has_user": True,
                "formatted": self.domain.capitalize(),
            }
            return render(request, 'benchmarks/profile.html', context)

    def post(self, request):
        user = authenticate(request, username=request.POST['username'], password=request.POST['password'])
        if user is not None:
            login(request, user)
            # Lightweight profile shell after login
            base_context = get_context(user, domain=self.domain)
            
            # Only include essential context for the shell
            context = {
                "user": user,
                "domain": self.domain,
                "has_user": True,
                "formatted": self.domain.capitalize(),
            }
            return render(request, 'benchmarks/profile.html', context)
        else:
            context = {"Incorrect": True, 'form': LoginForm, "domain": self.domain,
                       'formatted': self.domain.capitalize()}
            return render(request, 'benchmarks/login.html', context)


class Password(View):

    def get(self, request):
        form = PasswordResetForm()
        return render(request, 'benchmarks/password.html', {'form': form})

    def post(self, request):
        form = PasswordResetForm(request.POST)
        username = request.POST["email"]
        user = None
        try:
            user = User.objects.get_by_natural_key(username)
        except User.DoesNotExist:
            pass
        if form.is_valid() and user is not None:
            # Retrieve requested user:
            username = request.POST["email"]
            user = User.objects.get_by_natural_key(username)
            to_email = username

            # Send an email to the user with the token:
            mail_subject = 'Change Password Request'
            current_site = get_current_site(request)
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            token = account_activation_token.make_token(user)
            activation_link = f"https://{current_site}/password-change/{uid}/{token}"
            message = (f"Hello!\n\n"
                       f"Please click or paste the following link to change your password:\n{activation_link}\n\n"
                       f"If you encounter any trouble, reach out to Martin (msch@mit.edu) or Kartik (kpradeep@mit.edu)."
                       f"Thanks,\n"
                       f"The Brain-Score Team")
            email = EmailMessage(mail_subject, message, to=[to_email])
            email.send()
            return render(request, 'benchmarks/password-confirm.html')
        elif form.errors:
            context = {'form': form}
            return render(request, 'benchmarks/password.html', context)
        else:
            context = {"activation_email": False, 'password_email': False, 'form': LoginForm}
            return render(request, 'benchmarks/login.html', context)


class ChangePassword(View):

    def get(self, request, uidb64, token):
        try:
            uid = force_str(urlsafe_base64_decode(uidb64))
            user = User.objects.get(pk=uid)
        except(TypeError, ValueError, OverflowError, User.DoesNotExist):
            user = None

        if user is not None and account_activation_token.check_token(user, token):
            # reset password:
            form = SetPasswordForm(user=user)

            return render(request, 'benchmarks/password.html', {'form': form})

        else:
            return HttpResponse('Password change link is invalid!')

    def post(self, request, uidb64, token):
        try:
            uid = force_str(urlsafe_base64_decode(uidb64))
            user = User.objects.get(pk=uid)
        except(TypeError, ValueError, OverflowError, User.DoesNotExist):
            user = None
        form = SetPasswordForm(user=user, data=request.POST)
        if form.is_valid():
            user.set_password(request.POST["new_password1"])
            user.save()
            user.is_active = True
            return HttpResponseRedirect(f'../../../profile/')
        elif form.errors:
            context = {'form': form}
            return render(request, 'benchmarks/password.html', context)
        else:
            return render(request, 'benchmarks/password.html', {'form': form})


class PublicAjax(View):
    """
    deals with asynchronous user requests to change model public visibility
    """

    def post(self, request):
        # data contains a dictionary of model identifiers to a boolean setting of public
        data = json.loads(request.body)
        model_id, public = data['id'], data['public']
        model = Model.objects.get(id=model_id)
        verify_user_model_access(user=request.user, model=model)
        model.public = public
        model.save(update_fields=['public'])
        
        return JsonResponse("success", safe=False)


def trigger_leaderboard_refresh():
    """
    Trigger the Jenkins "Refresh Leaderboard" job with dev parameter
    """
    try:
        env = os.getenv("CACHE_ENV", "") 
        database = "prod" if env == "production" else "dev"
        auth = get_secret("jenkins_url")
        jenkins_url = auth["url"]
        auth = get_secret("cache_refresh_url")
        refresh_url = auth["url"]
        request_url = f"{jenkins_url}{refresh_url}{database}"
        auth = get_secret("brainscore-website_jenkins_access_aws")
        auth = (auth['user'], auth['password'])
        _logger.debug(f"Triggering leaderboard refresh: {request_url}")
        
        response = requests.post(request_url, auth=auth)
        response.raise_for_status()
        _logger.debug("Leaderboard refresh job triggered successfully")
    except Exception as e:
        _logger.error(f"Failed to trigger leaderboard refresh: {e}")


class RefreshLeaderboardAjax(View):
    """Explicit endpoint to trigger leaderboard refresh Jenkins job on demand."""
    def post(self, request):
        try:
            trigger_leaderboard_refresh()
            return JsonResponse({"status": "ok"})
        except Exception as e:
            return JsonResponse({"status": "error", "message": str(e)}, status=500)


def verify_user_model_access(user, model):
    # make sure user is allowed to perform this operation: either model owner or superuser
    if not (user.is_superuser or model.owner == user):
        raise PermissionDenied(f"User {user} is not allowed access to model {model}")


def split_identifier_version(versioned_benchmark_identifier):
    """
    Separates a versioned benchmark identifier into identifier and version.
    :param versioned_benchmark_identifier: the combined specifier of identifier and version,
        e.g. `dicarlo.MajajHong2015.V4-pls_v3`
    :return: the benchmark identifier and version separate, e.g. `dicarlo.MajajHong2015.V4-pls` and `3`
    """
    identifier_version_split = versioned_benchmark_identifier.split('_v')
    # re-combine all components but the last (aka the version). This avoids identifiers being split at `_v`,
    # e.g. Marques2020_Ringach2002-circular_variance
    identifier = '_v'.join(identifier_version_split[:-1])
    version = identifier_version_split[-1]
    return identifier, version


def get_secret(secret_name, region_name='us-east-2'):
    session = boto3.session.Session()
    _logger.info("Fetch secret from secret manager")
    try:
        client = session.client(
            service_name='secretsmanager',
            region_name=region_name,
        )
        get_secret_value_response = client.get_secret_value(
            SecretId=secret_name
        )
    except ClientError as e:
        if e.response['Error']['Code'] == 'ResourceNotFoundException':
            _logger.error("The requested secret " + secret_name + " was not found")
        elif e.response['Error']['Code'] == 'InvalidRequestException':
            _logger.error("The request was invalid due to:", e)
        elif e.response['Error']['Code'] == 'InvalidParameterException':
            _logger.error("The request had invalid params:", e)
        raise e
    except Exception as e:
        _logger.error("The request failed with:", e)
        raise e
    else:
        # Secrets Manager decrypts the secret value using the associated KMS CMK
        # Depending on whether the secret was a string or binary, only one of these fields will be populated
        _logger.info(f'Secret {secret_name}successfully fetched')
        if 'SecretString' in get_secret_value_response:
            _logger.info("Inside string response...")
            return json.loads(get_secret_value_response['SecretString'])
        else:
            _logger.info("Inside binary response...")
            return get_secret_value_response['SecretBinary']
