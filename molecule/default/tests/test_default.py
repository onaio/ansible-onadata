import json
import os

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


def test_virtualenv_recreated_for_new_python(host):
    venv = "/home/onadata/.virtualenvs/onadata"
    assert not host.file(f"{venv}/stale-marker").exists
    version = host.check_output(
        f"{venv}/bin/python -c 'import sys; print(\"%d.%d\" % sys.version_info[:2])'"
    )
    assert version == "3.13"


def test_rendered_settings(host):
    # Needs converge.yml's time limit, proxy header and two OIDC servers.
    script = (
        "import json, django; django.setup()\n"
        "from django.conf import settings\n"
        "from onadata.celeryapp import app\n"
        "print(json.dumps({\n"
        "    'task_time_limit': app.conf.task_time_limit,\n"
        "    'oidc_servers': sorted(settings.OPENID_CONNECT_AUTH_SERVERS),\n"
        "    'proxy_ssl_header': list(settings.SECURE_PROXY_SSL_HEADER),\n"
        "}))\n"
    )
    result = host.run(
        "cd /home/onadata/app && "
        "DJANGO_SETTINGS_MODULE=onadata.preset.local_settings "
        "/home/onadata/.virtualenvs/onadata/bin/python -B -c %s",
        script,
    )
    assert result.rc == 0, result.stderr

    rendered = json.loads(result.stdout.strip().splitlines()[-1])
    assert rendered["task_time_limit"] == 3600
    assert rendered["oidc_servers"] == ["first", "second"]
    assert rendered["proxy_ssl_header"] == ["HTTP_X_FORWARDED_PROTO", "https"]
