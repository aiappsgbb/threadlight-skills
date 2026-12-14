#!/bin/sh
# azd preprovision + predown hook (reuse, v6 item 5): never let azd own the
# resource group of a REUSED Foundry project or AI Search service.
#
# For a resource-group-scoped template, `azd down` lists every resource of
# AZURE_RESOURCE_GROUP and deletes that resource group. If the azd env pointed at
# the resource group that holds the reused project or search service, `azd down`
# would delete them with everything else there. This hook stops provision and
# down in that case. The reused resource groups are written here by
# generate_only.py; THREADLIGHT_EXISTING_PROJECT_ID / THREADLIGHT_EXISTING_SEARCH_ID
# override them as they override the Bicep parameters.
set -eu

TARGET="${AZURE_RESOURCE_GROUP:-}"
[ -n "$TARGET" ] || exit 0
target=$(printf '%s' "$TARGET" | tr '[:upper:]' '[:lower:]')

for id in "${THREADLIGHT_EXISTING_PROJECT_ID:-__EXISTING_PROJECT_ID__}" \
          "${THREADLIGHT_EXISTING_SEARCH_ID:-__EXISTING_SEARCH_ID__}"; do
  case "$id" in /subscriptions/*) ;; *) continue ;; esac
  rg=$(printf '%s' "$id" | cut -d/ -f5 | tr '[:upper:]' '[:lower:]')
  if [ "$rg" = "$target" ]; then
    echo "reuse-guard: AZURE_RESOURCE_GROUP ($TARGET) holds a reused resource ($id)." >&2
    echo "  azd down deletes that whole resource group. Use a new resource group for the pilot:" >&2
    echo "  azd env set AZURE_RESOURCE_GROUP rg-<env-name>" >&2
    exit 1
  fi
done
