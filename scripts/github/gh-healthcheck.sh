#!/usr/bin/env bash
# Reset the local GitHub CLI TLS/proxy environment and verify gh access.
#
# Usage:
#   scripts/github/gh-healthcheck.sh

set -euo pipefail

unset SSL_CERT_FILE _SSL_CERT_FILE
unset HTTP_PROXY HTTPS_PROXY ALL_PROXY NO_PROXY http_proxy https_proxy all_proxy no_proxy

env | grep -iE 'ssl_cert|http_proxy|https_proxy' || true
gh run list --repo mrturo-pf/pf-base --limit 5
