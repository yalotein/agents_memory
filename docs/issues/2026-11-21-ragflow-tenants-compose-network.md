# 2026-11-21: `ragflow-tenants` is not on RAGFlow's Docker network

**Status:** resolved 2026-11-21 · **Priority:** medium · **Found by:** the plain-language docs review
([changelog](../changelogs/2026-11-21-plain-language-docs.md))

## Problem

`docker-compose.platform.ragflow.yml` connects the `platform`, `gateway` and `retention`
services to RAGFlow's Docker network, but not the `ragflow-tenants` service. The deployment
guide recommends running RAGFlow in Docker. In that setup, the scheduled `reconcile` job
cannot reach `ragflow-cpu:9381`, so new workspaces are not given their RAGFlow tenant by the
job.

## Fix

Add `ragflow-tenants` to the override file with the same network entry as `retention`. Add
an assertion to `tests/test_compose_env.py` that every service which talks to RAGFlow is on
that network. Then remove the warning in
[`docs/usage/ragflow-tenants.md`](../usage/ragflow-tenants.md).

## Resolution

Fixed on 2026-11-21 after the 0.3.1 tag, with a test that fails without the fix: `ragflow-tenants` joins the RAGFlow network in `docker-compose.platform.ragflow.yml`, and `tests/test_compose_env.py::test_every_service_that_calls_ragflow_joins_its_docker_network` checks every service that calls RAGFlow.
