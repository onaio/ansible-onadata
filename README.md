Ansible: Onadata ![CI](https://github.com/onaio/ansible-onadata/workflows/CI/badge.svg?master)
================

This role installs and configures [Ona Data](https://github.com/onaio/onadata).

Check the [examples](./examples) directory for example deployments.

Requirements
------------

Ona Data requires the following services to be set up (not handled by this role):
  - PostgreSQL
  - RabbitMQ (if Celery broker set to RabbitMQ)
  - Redis (if Celery results backend or caching set to Redis)
  - Memcached (if Celery results backend or caching set to Memcached)
  - An MQTT Broker (if MQTT support is enabled). EMQTT recommended

Role Variables
--------------

See [defaults/main.yml](./defaults/main.yml) for the full list. The main ones:

  - `onadata_version` (default `v5.31.9`): the onadata git tag or branch to deploy
  - `onadata_python_source_version` (default `3.13`): the Python version for the virtualenv
  - `onadata_java_version` (default `11`): the OpenJDK JRE version to install

Dependencies
------------

Role dependencies are:
  - [onaio.ssl-certificates](https://github.com/onaio/ansible-ssl-certificates)
  - [onaio.django](https://github.com/onaio/ansible-django)

Example Playbook
----------------

License
-------

Apache 2
