#!/usr/bin/env bash
# Rename the pf-svc-income database secret through a controlled Cloud Run cutover.
# Secret values are streamed by gcloud and are never printed or written to disk.
# Run from Cloud Shell or another perimeter-authorized environment; this does not
# bypass VPC Service Controls from an unauthorized local network.

set -euo pipefail

PROJECT_ID=""
REGION=""
SERVICE=""
SOURCE_SECRET=""
DESTINATION_SECRET=""
RUNTIME_SERVICE_ACCOUNT=""
IMAGE=""
HEALTH_URL=""
AUTHENTICATED_URL=""
API_KEY_ENV=""
ENV_FILE="secrets/.env.imp020.local"
DELETE_OLD=0
CONFIRM_DELETE_OLD=0
FORCE_COPY=0
TRAFFIC_SHIFTED=0
PREVIOUS_REVISION=""

usage() {
  cat <<'EOF'
Usage:
  rename-pf-svc-income-database-secret.sh [--delete-old --confirm-delete-old]

All deployment values are loaded from the git-ignored `secrets/.env.imp020.local` file.
The only operational flags are the two-phase cleanup controls below.

Optional:
  --force-copy               Add a new version if the destination secret already exists.
  --delete-old               Delete PF_DATABASE_URL after all validations pass.
  --confirm-delete-old       Required together with --delete-old; prevents accidental
                             deletion of the rollback source secret.
  -h, --help                 Show this help.

Examples:
  # Execution 1: migrate, deploy, validate, and retain the old secret.
  ./scripts/gcp/rename-pf-svc-income-database-secret.sh

  # Execution 2: after the rollback window, validate the active revision and delete
  # the old secret. Run this as a separate command.
  ./scripts/gcp/rename-pf-svc-income-database-secret.sh \
    --delete-old --confirm-delete-old

Safety:
  - The source value is never printed, logged, or stored locally.
  - The old secret is retained unless both deletion flags are provided.
  - A failed post-cutover validation attempts to restore traffic to the previous revision.
  - The script does not bypass VPC Service Controls. Local execution without VPN works
    only when the caller's environment is otherwise authorized by the perimeter.
EOF
}

error() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 1
}

require_command() {
  command -v "$1" >/dev/null 2>&1 || error "required command not found: $1"
}

load_sensitive_env() {
  [[ -f "$ENV_FILE" ]] || error "env file does not exist: $ENV_FILE"
  local env_dir env_name
  env_dir=$(cd "$(dirname "$ENV_FILE")" && pwd)
  env_name=$(basename "$ENV_FILE")
  git -C "$env_dir" check-ignore -q -- "$env_name" \
    || error "sensitive env file is not git-ignored: $ENV_FILE"
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
}

validate_config() {
  local variable
  for variable in PROJECT_ID REGION SERVICE SOURCE_SECRET DESTINATION_SECRET \
    RUNTIME_SERVICE_ACCOUNT IMAGE HEALTH_URL AUTHENTICATED_URL API_KEY_ENV; do
    [[ -n "${!variable}" ]] || error "$variable is missing from $ENV_FILE"
  done
  [[ -n "${!API_KEY_ENV:-}" ]] || error "API key environment variable is empty: $API_KEY_ENV"
}

parse_args() {
  while (($# > 0)); do
    case "$1" in
      --force-copy) FORCE_COPY=1; shift ;;
      --delete-old) DELETE_OLD=1; shift ;;
      --confirm-delete-old) CONFIRM_DELETE_OLD=1; shift ;;
      -h|--help) usage; exit 0 ;;
      *) error "unknown argument: $1" ;;
    esac
  done

  if ((DELETE_OLD == 1 && CONFIRM_DELETE_OLD == 0)); then
    error "--delete-old requires --confirm-delete-old"
  fi
}

verify_identity() {
  local active_project
  active_project=$(gcloud config get-value project 2>/dev/null || true)
  [[ "$active_project" == "$PROJECT_ID" ]] || error "gcloud project is '${active_project:-unset}', expected '$PROJECT_ID'"
  gcloud projects describe "$PROJECT_ID" --format='value(projectId)' >/dev/null
}

secret_exists() {
  gcloud secrets describe "$1" --project="$PROJECT_ID" --format='value(name)' >/dev/null 2>&1
}

copy_secret() {
  if secret_exists "$DESTINATION_SECRET"; then
    ((FORCE_COPY == 1)) || error "destination exists: $DESTINATION_SECRET (use --force-copy to add a version)"
    printf 'Destination exists; adding a version: %s\n' "$DESTINATION_SECRET"
  else
    gcloud secrets create "$DESTINATION_SECRET" --project="$PROJECT_ID" \
      --replication-policy=automatic --quiet >/dev/null
    printf 'Created destination secret: %s\n' "$DESTINATION_SECRET"
  fi

  gcloud secrets versions access latest --secret="$SOURCE_SECRET" --project="$PROJECT_ID" \
    | gcloud secrets versions add "$DESTINATION_SECRET" --data-file=- \
      --project="$PROJECT_ID" --quiet >/dev/null
  printf 'Copied the latest secret version without printing its value.\n'
}

grant_runtime_access() {
  local service_account="$1"
  gcloud secrets add-iam-policy-binding "$DESTINATION_SECRET" --project="$PROJECT_ID" \
    --member="serviceAccount:$service_account" --role='roles/secretmanager.secretAccessor' \
    --quiet >/dev/null
  printf 'Granted Secret Manager access to the runtime service account.\n'
}

capture_previous_revision() {
  PREVIOUS_REVISION=$(gcloud run services describe "$SERVICE" --region="$REGION" \
    --project="$PROJECT_ID" --format='value(status.traffic[0].revisionName)')
  [[ -n "$PREVIOUS_REVISION" ]] || error "could not determine the current traffic revision"
  printf 'Previous traffic revision: %s\n' "$PREVIOUS_REVISION"
}

verify_active_revision_secret() {
  local active_revision
  active_revision=$(gcloud run services describe "$SERVICE" --region="$REGION" \
    --project="$PROJECT_ID" --format='value(status.traffic[0].revisionName)')
  [[ -n "$active_revision" ]] || error "could not determine the active traffic revision"

  local env
  env=$(gcloud run revisions describe "$active_revision" --region="$REGION" \
    --project="$PROJECT_ID" --format='yaml(spec.containers[0].env)')
  grep -q "name: $DESTINATION_SECRET" <<<"$env" \
    || error "active revision does not reference $DESTINATION_SECRET"
  grep -q "name: $SOURCE_SECRET" <<<"$env" \
    && error "active revision still references $SOURCE_SECRET"
  printf 'Active revision %s references the new database secret.\n' "$active_revision"
}

deploy_revision() {
  gcloud run deploy "$SERVICE" --project="$PROJECT_ID" --region="$REGION" \
    --image="$IMAGE" --no-traffic \
    --update-secrets="${DESTINATION_SECRET}=${DESTINATION_SECRET}:latest" \
    --remove-secrets="$SOURCE_SECRET" --quiet >/dev/null
  printf 'Created a new no-traffic revision.\n'
}

verify_revision_secret() {
  local revision
  revision=$(gcloud run services describe "$SERVICE" --region="$REGION" \
    --project="$PROJECT_ID" --format='value(status.latestReadyRevisionName)')
  [[ -n "$revision" ]] || error "new revision is not ready"

  local env
  env=$(gcloud run revisions describe "$revision" --region="$REGION" --project="$PROJECT_ID" \
    --format='yaml(spec.containers[0].env)')
  grep -q "name: $DESTINATION_SECRET" <<<"$env" \
    || error "new revision does not reference $DESTINATION_SECRET"
  if grep -q "name: $SOURCE_SECRET" <<<"$env"; then
    error "new revision still references $SOURCE_SECRET"
  fi
  printf 'Revision %s references only the new database secret mapping.\n' "$revision"
}

shift_traffic() {
  gcloud run services update-traffic "$SERVICE" --region="$REGION" --project="$PROJECT_ID" \
    --to-latest --quiet >/dev/null
  TRAFFIC_SHIFTED=1
  printf 'Traffic shifted to the new revision.\n'
}

check_http() {
  local url="$1" status
  status=$(curl --fail-with-body --silent --show-error --location --max-time 30 \
    --output /dev/null --write-out '%{http_code}' "$url") || error "health check failed: $url"
  [[ "$status" == 2* ]] || error "health check returned HTTP $status: $url"
  printf 'HTTP check passed: %s\n' "$url"
}

check_authenticated() {
  [[ -n "$AUTHENTICATED_URL" ]] || return 0
  local api_key="${!API_KEY_ENV}" status
  status=$(curl --fail-with-body --silent --show-error --location --max-time 30 \
    --header "X-API-Key: $api_key" --output /dev/null --write-out '%{http_code}' \
    "$AUTHENTICATED_URL") || error "authenticated check failed: $AUTHENTICATED_URL"
  [[ "$status" == 2* ]] || error "authenticated check returned HTTP $status"
  printf 'Authenticated check passed: %s\n' "$AUTHENTICATED_URL"
}

rollback_traffic() {
  ((TRAFFIC_SHIFTED == 1)) || return 0
  printf 'Validation failed; restoring traffic to %s.\n' "$PREVIOUS_REVISION" >&2
  gcloud run services update-traffic "$SERVICE" --region="$REGION" --project="$PROJECT_ID" \
    --to-revisions="$PREVIOUS_REVISION=100" --quiet >/dev/null || \
    printf 'WARNING: automatic traffic rollback failed; restore it manually.\n' >&2
}

cleanup_old_secret() {
  ((DELETE_OLD == 1)) || return 0
  gcloud secrets delete "$SOURCE_SECRET" --project="$PROJECT_ID" --quiet
  printf 'Deleted old secret after successful validation: %s\n' "$SOURCE_SECRET"
}

main() {
  parse_args "$@"
  require_command gcloud
  require_command curl
  require_command git
  load_sensitive_env
  validate_config
  verify_identity
  secret_exists "$SOURCE_SECRET" || error "source secret does not exist: $SOURCE_SECRET"

  printf 'Project: %s\nService: %s\nRegion: %s\n' "$PROJECT_ID" "$SERVICE" "$REGION"
  printf 'Source secret: %s\nDestination secret: %s\n' "$SOURCE_SECRET" "$DESTINATION_SECRET"

  if ((DELETE_OLD == 1)); then
    verify_active_revision_secret
    check_http "$HEALTH_URL"
    check_authenticated
    cleanup_old_secret
    printf '\nRollback-window cleanup completed successfully.\n'
    return 0
  fi

  copy_secret
  grant_runtime_access "$RUNTIME_SERVICE_ACCOUNT"
  capture_previous_revision
  trap rollback_traffic ERR
  deploy_revision
  verify_revision_secret
  shift_traffic
  check_http "$HEALTH_URL"
  check_authenticated
  trap - ERR
  cleanup_old_secret
  printf '\nSecret cutover completed successfully.\n'
  if ((DELETE_OLD == 0)); then
    printf 'Rollback source retained: %s\n' "$SOURCE_SECRET"
  fi
}

main "$@"
