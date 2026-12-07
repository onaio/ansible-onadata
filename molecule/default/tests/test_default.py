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

    # The scenario has no database, so Django itself may answer 500;
    # the uWSGI log shows whether the onadata WSGI app actually loaded.
    app_loaded = host.run("grep -rh 'WSGI app 0' /var/log/onadata")
    assert "ready" in app_loaded.stdout, app_loaded.stdout + app_loaded.stderr
