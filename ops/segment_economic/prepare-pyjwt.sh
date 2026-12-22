#!/usr/bin/env bash
set -eu -o pipefail
umask 077
test -n "${RUNNER_TEMP:-}"
test ! -e "$RUNNER_TEMP/alfa-economic-pyjwt-2.15.0.whl"
out="$RUNNER_TEMP/alfa-economic-pyjwt-2.15.0.whl"
curl --silent --show-error --fail --proto '=https' --max-time 8 --max-filesize 33680 'https://files.pythonhosted.org/packages/e8/55/40e45bf052ee8ee12a4dfd785519660f8effa7b065442b91646ec6828619/pyjwt-2.15.0-py3-none-any.whl' --output "$out"
printf '7a3742debf6b879e912dbb9819ceec1594be812452b78c5f2e2dfc56564954f8  %s\n' "$out" | sha256sum --check --status
PYTHONPATH="$out" /usr/bin/python3 -B -c "import jwt,cryptography; assert jwt.__version__=='2.15.0' and 'alfa-economic-pyjwt-2.15.0.whl' in jwt.__file__"
