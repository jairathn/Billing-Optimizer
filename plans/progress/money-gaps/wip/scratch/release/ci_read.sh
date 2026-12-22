#!/bin/bash
# the newest release-checks run: each job's state, and for a finished job its RESULT and FAILED lines. usage: ci_read.sh [run id]
R=repos/jairathn/billing-optimizer/actions
ID=${1:-$(gh api "$R/workflows/release-checks.yml/runs?per_page=1" --jq '.workflow_runs[0].id')}
gh api "$R/runs/$ID" --jq '[.id,.status,.conclusion,.created_at,.updated_at,.head_sha[0:8]] | @tsv'
gh api "$R/runs/$ID/jobs?per_page=50" --jq '.jobs[] | [.id,.name,.status,.conclusion,.started_at,.completed_at] | @tsv' | sort -t$'\t' -k2 | while IFS=$'\t' read -r id name st con a b; do
  echo "$name: $st $con ${a:11:8} to ${b:11:8}"
  if [ "$st" = completed ] && [ -n "${SHOW:-}" ]; then gh api "$R/jobs/$id/logs" 2>/dev/null | sed -E 's/^[0-9TZ:.-]+ //' | grep -E '^(Python 3|log_[0-9]+|  FAILED|  allowed|  the run did not|RESULT|NODE|[0-9a-f]{8} )' | cut -c1-240; fi
done
