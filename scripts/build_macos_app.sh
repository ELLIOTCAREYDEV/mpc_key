#!/usr/bin/env bash
# Builds dist/MPC1000 Key Mapper.app. Used identically by local developers and CI
# so the two never drift apart -- see packaging/mpc_key.spec for the actual spec.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

pip install -r requirements.txt -r requirements-build.txt
pyinstaller packaging/mpc_key.spec --noconfirm
