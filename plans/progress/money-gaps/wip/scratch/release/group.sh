#!/bin/bash
# run a list of test files of a tree in N parts at once, detached. usage: group.sh <tree> <label> <python> <parts> <file>...   (results: $SP/grp_<label>_<i>.out)
SP=/tmp/claude-0/s/878973820359/scratchpad; T=$1; L=$2; PY=$3; N=$4; shift 4
F=("$@"); cd "$T" || exit 1
for ((i=0; i<N; i++)); do
  part=(); for ((j=i; j<${#F[@]}; j+=N)); do part+=("${F[$j]}"); done
  [ ${#part[@]} -eq 0 ] && continue
  mkdir -p "$SP/grptmp_${L}_$i"
  ( setsid nohup env TMPDIR="$SP/grptmp_${L}_$i" PYTHONDONTWRITEBYTECODE=1 $PY -m pytest -q -p no:cacheprovider -o addopts="" -o tmp_path_retention_policy=failed -x --maxfail=60 "${part[@]}" > "$SP/grp_${L}_$i.out" 2>&1 < /dev/null; echo "EXIT $?" >> "$SP/grp_${L}_$i.out" ) &
done
