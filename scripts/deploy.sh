#!/usr/bin/env bash

set -Eeuo pipefail

exec ssh -t gambit-oz \
    'export PATH="$HOME/.local/bin:$PATH"; cd /opt/apps/gambit && scripts/deploy-production.sh'
