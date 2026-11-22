# extensions

Tests of the RAGFlow client in `agents_memory/memory`. The plain tests run anywhere. The
`*_live.py` tests change a real RAGFlow and skip unless you point them at one.

| Files | What they cover |
| --- | --- |
| [test_ragflow_index.py](test_ragflow_index.py), [test_ragflow_index_corpus.py](test_ragflow_index_corpus.py) | The RAGFlow client with no RAGFlow, network or database: the no-op client and the document calls |
| [test_ragflow_index_live.py](test_ragflow_index_live.py) | The RAGFlow client against a real RAGFlow (`ragflow` pytest marker; needs `RAGFLOW_API_KEY` and `RAGFLOW_BASE_URL`) |
| [test_ragflow_admin_live.py](test_ragflow_admin_live.py), [test_ragflow_tenants_live.py](test_ragflow_tenants_live.py), [test_ragflow_migrate_live.py](test_ragflow_migrate_live.py), [test_ragflow_cross_tenant_live.py](test_ragflow_cross_tenant_live.py) | Per-workspace RAGFlow tenants on a real RAGFlow: the admin client, creating and retiring a tenant, moving a team's documents into its tenant, and checking one tenant cannot read another's data. They run only with `AGENTS_MEMORY_ALLOW_MUTATING_RAGFLOW_TESTS=1` and a test RAGFlow; each file's docstring lists the rest. |
