#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
if [[ -z "${RAGFLOW_PYTHON:-}" || ! -x "$RAGFLOW_PYTHON" ]]; then
  echo "Set RAGFLOW_PYTHON to an executable Python in the locked RAGFlow runtime." >&2
  exit 2
fi

runtime_dir="$(mktemp -d /tmp/am-docgen-runtime.XXXXXX)"
image_tag="am-pandoc-docgen-qa:3.1.3-$$"
cleanup() {
  docker image rm -f "$image_tag" >/dev/null 2>&1 || true
  rm -rf "$runtime_dir"
}
trap cleanup EXIT

mkdir -p "$runtime_dir/bin" "$runtime_dir/cache/xdg" \
  "$runtime_dir/cache/texmf-var" "$runtime_dir/cache/texmf-config" \
  "$runtime_dir/cache/texmf-cache" "$runtime_dir/cache/texmf-vartmp"
docker build --pull=false -f "$repo_root/scripts/ci/Dockerfile.ragflow-docgen-qa" \
  -t "$image_tag" "$repo_root"

for executable in pandoc xelatex; do
  if [[ "$executable" == "pandoc" ]]; then
    pandoc_flag=""
  else
    pandoc_flag="--entrypoint xelatex"
  fi
  cat >"$runtime_dir/bin/$executable" <<EOF
#!/bin/sh
exec docker run --rm --network none --user "\$(id -u):\$(id -g)" \\
  --env XDG_CACHE_HOME=$runtime_dir/cache/xdg \\
  --env TEXMFVAR=$runtime_dir/cache/texmf-var \\
  --env TEXMFCONFIG=$runtime_dir/cache/texmf-config \\
  --env TEXMFCACHE=$runtime_dir/cache/texmf-cache \\
  --env VARTEXFONTS=$runtime_dir/cache/texmf-vartmp \\
  -i -v /tmp:/tmp $pandoc_flag $image_tag "\$@"
EOF
  chmod 700 "$runtime_dir/bin/$executable"
done

cd "$repo_root"
PYPANDOC_PANDOC="$runtime_dir/bin/pandoc" \
  PATH="$runtime_dir/bin:$PATH" PYTHONPATH=. \
  "$RAGFLOW_PYTHON" scripts/ci/run_ragflow_doc_generator_smoke.py
