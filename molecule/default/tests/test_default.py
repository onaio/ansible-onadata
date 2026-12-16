import json
import os
import shlex

import testinfra.utils.ansible_runner

testinfra_hosts = testinfra.utils.ansible_runner.AnsibleRunner(
    os.environ['MOLECULE_INVENTORY_FILE']
).get_hosts('all')


def test_hosts_file(host):
    f = host.file('/etc/hosts')

    assert f.exists
    assert f.user == 'root'
    assert f.group == 'root'


def test_django_service(host):
    onadata = host.service("onadata")
    assert onadata.is_running
    assert onadata.is_enabled

    celeryd_onadata = host.service("celeryd-onadata")
    assert celeryd_onadata.is_running
    assert celeryd_onadata.is_enabled

    celerybeat_onadata = host.service("celerybeat-onadata")
    assert celerybeat_onadata.is_running
    assert celerybeat_onadata.is_enabled


def test_versioned_release_marker(host):
    app = host.file("/home/onadata/app")
    assert app.is_symlink

    marker = host.file("/home/onadata/app/.deployed_version")
    assert marker.exists
    assert len(marker.content_string.strip()) == 40


def test_deploys_default_onadata_version(host):
    tag = host.run(
        "git ls-remote https://github.com/onaio/onadata.git "
        "refs/tags/v5.31.9 refs/tags/v5.31.9^{}"
    )
    assert tag.rc == 0 and tag.stdout, tag.stderr
    tag_commit = tag.stdout.splitlines()[-1].split()[0]

    marker = host.file("/home/onadata/app/.deployed_version")
    assert marker.content_string.strip() == tag_commit

    head = host.run("git -c safe.directory='*' -C /home/onadata/app rev-parse HEAD")
    assert head.stdout.strip() == tag_commit, head.stderr


def test_venv_uses_requested_python(host):
    venv_python = host.run("/home/onadata/.virtualenvs/onadata/bin/python --version")
    assert venv_python.rc == 0
    assert venv_python.stdout.strip().startswith("Python 3.13.")


def test_app_answers_http(host):
    status = host.run(
        "/home/onadata/.virtualenvs/onadata/bin/python -c "
        "\"import urllib.request, urllib.error\n"
        "try:\n"
        "    print(urllib.request.urlopen('http://localhost:9000/status', timeout=30).status)\n"
        "except urllib.error.HTTPError as e:\n"
        "    print(e.code)\""
    )
    assert status.rc == 0, status.stderr
    assert status.stdout.strip().isdigit(), status.stdout

    # The scenario has no database, so Django can answer 500. The uWSGI log
    # shows if the onadata WSGI app loaded.
    app_loaded = host.run("grep -rh 'WSGI app 0' /var/log/onadata")
    assert "ready" in app_loaded.stdout, app_loaded.stdout + app_loaded.stderr


def test_custom_template_tracks_configured_remote(host):
    remote = host.run("git -c safe.directory='*' -C /home/onadata/app remote get-url template")
    assert remote.rc == 0, remote.stderr
    assert remote.stdout.strip() == "https://github.com/onaio/onadata-template.git"

    marker = host.file("/home/onadata/app/.custom_template_version")
    upstream = host.run(
        "git ls-remote https://github.com/onaio/onadata-template.git master"
    )
    assert marker.content_string.strip() == upstream.stdout.split()[0]
    assert host.file("/home/onadata/app/onadata/libs/custom_template").is_directory


def load_settings(host, expression):
    result = host.run(
        "cd /home/onadata/app && DJANGO_SETTINGS_MODULE=onadata.preset.local_settings "
        "/home/onadata/.virtualenvs/onadata/bin/python -c "
        "\"import json; from django.conf import settings; "
        f"print(json.dumps({expression}, default=str))\""
    )
    assert result.rc == 0, result.stderr
    return result.stdout.strip()


def test_settings_keep_the_app_middleware(host):
    middleware = json.loads(load_settings(host, "list(settings.MIDDLEWARE)"))

    assert middleware[0] == "corsheaders.middleware.CorsMiddleware"
    for name in (
        "django.middleware.security.SecurityMiddleware",
        "onadata.libs.profiling.sql.SqlTimingMiddleware",
        "django_otp.middleware.OTPMiddleware",
        "onadata.libs.utils.middleware.ActivityTrackingMiddleware",
        "csp.middleware.CSPMiddleware",
    ):
        assert middleware.count(name) == 1, name
    session = middleware.index("django.contrib.sessions.middleware.SessionMiddleware")
    assert session < middleware.index("django.middleware.common.CommonMiddleware")
    assert session < middleware.index("django.middleware.csrf.CsrfViewMiddleware")


def test_settings_send_a_report_only_csp(host):
    policy = json.loads(load_settings(host, "settings.CONTENT_SECURITY_POLICY_REPORT_ONLY"))
    assert policy["DIRECTIVES"]["default-src"] == ["'self'"]
    assert "data:" in policy["DIRECTIVES"]["img-src"]
    assert load_settings(host, "getattr(settings, 'CONTENT_SECURITY_POLICY', None)") == "null"


def test_settings_keep_the_csrf_token_in_a_cookie(host):
    assert load_settings(host, "settings.CSRF_USE_SESSIONS") == "false"
    assert load_settings(host, "settings.CSRF_COOKIE_SECURE") == "true"


def test_settings_send_no_opener_policy_by_default(host):
    assert load_settings(host, "settings.SECURE_CROSS_ORIGIN_OPENER_POLICY") == "null"


def test_settings_use_celery_5_names(host):
    assert load_settings(host, "settings.CELERY_WORKER_MAX_TASKS_PER_CHILD") == "100"
    assert load_settings(host, "hasattr(settings, 'RAVEN_CONFIG')") == "false"


def test_virtualenv_recreated_for_new_python(host):
    venv = "/home/onadata/.virtualenvs/onadata"
    assert not host.file(f"{venv}/stale-marker").exists
    version = host.check_output(
        f"{venv}/bin/python -c 'import sys; print(\"%d.%d\" % sys.version_info[:2])'"
    )
    assert version == "3.13"


OIDC_CHECK = """
import json
from types import SimpleNamespace
from django.contrib.auth.models import User
from django.test import RequestFactory
from oauth2_provider.views import ConnectDiscoveryInfoView, JwksInfoView
from onadata.preset import local_settings

factory = RequestFactory()
discovery = ConnectDiscoveryInfoView.as_view()(
    factory.get('/o/.well-known/openid-configuration')
)
jwks = JwksInfoView.as_view()(factory.get('/o/.well-known/jwks.json'))
branding = local_settings._auth_branding(factory.get('/', HTTP_HOST='api.example.org'))
print(json.dumps({
    'discovery_status': discovery.status_code,
    'issuer': json.loads(discovery.content)['issuer'],
    'jwks_keys': len(json.loads(jwks.content)['keys']),
    'validator': local_settings._OIDCClaimsValidator.__name__,
    'unverified_email_claim': local_settings._oidc_standard_claims(
        User(username='alice', email='alice@example.org')
    )['email_verified'],
    'verified_email_claim': local_settings._oidc_standard_claims(SimpleNamespace(
        username='bob', email='bob@example.org', first_name='', last_name='',
        profile=SimpleNamespace(metadata={'is_email_verified': True}),
    ))['email_verified'],
    'branding': branding['AUTH_BRANDING']['app_name'],
    'context': local_settings._auth_template_context(None)['LOGIN_PAGE_URL'],
}))
"""


def test_oidc_provider_and_branding_settings(host):
    result = host.run(
        "cd /home/onadata/app && runuser -u onadata -- env "
        "DJANGO_SETTINGS_MODULE=onadata.preset.local_settings "
        "/home/onadata/.virtualenvs/onadata/bin/python manage.py shell -c "
        f"{shlex.quote(OIDC_CHECK)}"
    )
    assert result.rc == 0, result.stderr
    checks = json.loads(result.stdout.strip().splitlines()[-1])
    assert checks == {
        "discovery_status": 200,
        "issuer": "https://api.example.org/o",
        "jwks_keys": 1,
        "validator": "_OIDCClaimsValidator",
        "unverified_email_claim": False,
        "verified_email_claim": True,
        "branding": "Example",
        "context": "https://example.org/login",
    }


def test_celery_broker_transport_options_override_the_app(host):
    # onadata's celeryapp sets visibility_timeout to 10; the setting must win.
    options = host.check_output(
        "cd /home/onadata/app && runuser -u onadata -- env "
        "DJANGO_SETTINGS_MODULE=onadata.preset.local_settings "
        "/home/onadata/.virtualenvs/onadata/bin/python -c "
        "'import django; django.setup(); from onadata.celeryapp import app; "
        "print(app.conf.broker_transport_options)'"
    )
    assert options == "{'visibility_timeout': 7200}"
