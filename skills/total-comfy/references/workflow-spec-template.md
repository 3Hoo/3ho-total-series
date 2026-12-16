# Workflow sidecar authoring

Store `workflows/<name>.json` and `workflows/<name>.md` together.

Run `uv run python <skill>/describe_workflow.py <name>.json` to create/update a sidecar.
With no filenames, it processes the bundled catalog. No server, model, or GPU is used.

## Handwritten sections

- **용도:** when to choose this workflow and what it cannot do.
- **입력 설명:** actual callable keys, meaning, required/optional conditions, constraints.
- **출력 설명:** final versus intermediate results, server paths versus downloads, success criteria.
- **실행 환경·주의사항:** models, custom nodes, local/paid branches, unresolved limitations.
- **실행 예시:** concrete override syntax; label unexecuted examples honestly.

Sidecars are handwritten. The scaffold tool creates missing sidecars and removes obsolete generated blocks without touching the handwritten sections. After JSON changes, use `run_workflow.py <name>.json --list-vars` to verify the documented interface.

## Automatically extracted facts

Root SetNode sources, direct input candidates, known output candidates, wiring diagnostics, node types and model filenames (including subgraph definitions); API workflows list input paths.
SetNodes can carry internal tensors/meshes. Their source's first widget is not necessarily their actual value or a safe override.
Output discovery is heuristic, not a guarantee of files or a complete list of custom output nodes.
Subgraph-private controls are not root `--var` arguments. Inspect compiled API IDs for advanced `--set` overrides.

Do not infer required inputs, licensing, installed models, output quality, or successful export from an inventory.
A generated stub or `description.status=ok` means documentation exists, not that a human reviewed it.
