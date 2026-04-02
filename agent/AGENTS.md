# AGENT WORKFLOW SUBTREE

## OVERVIEW
`agent/` is the canvas workflow runtime (graph execution, node components, tool integrations, templates).

## WHERE TO LOOK
- Runtime graph engine: `agent/canvas.py`
- Component base contracts: `agent/component/base.py`
- Built-in nodes: `agent/component/*.py`
- External tools: `agent/tools/*.py`
- Workflow templates: `agent/templates/*.json`

## CONVENTIONS
- Node implementations follow `*Param` + component class patterns from `component/base.py`.
- Register new components/tools in existing registries; avoid hidden dynamic imports.
- Keep tool side effects explicit; return structured data for downstream nodes.
- Preserve canvas DSL compatibility when extending node params.

## ANTI-PATTERNS
- Do not hardcode tenant/session context inside generic components.
- Do not add component behavior that mutates global runtime state implicitly.
- Do not fork existing nodes for tiny param differences; extend existing params.

## COMMANDS
```bash
export PYTHONPATH=$(pwd)
pytest agent/test/ -q
```

## NOTES
- `agent/templates/` holds workflow JSON templates used for quick starts.
- If a change touches component params, verify canvas serialization/deserialization still round-trips.
