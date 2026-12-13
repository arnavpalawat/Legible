#!/usr/bin/env bash
# Start the ad test: preflight checks, deploy the page + collector, turn collection on,
# print the URL the ad should point at. Run from the repo root:  adtest/launch.sh
#
# It refuses to start unless predictions.json still hashes to the value in
# predictions.sha256, that hash was posted on GitHub issue #1 (the timestamped
# witness), the site build is the pre-registered one, and the tests pass.
# It deploys to Krish's Modal workspace (a public URL) and costs a little Modal CPU time.
set -euo pipefail
PY=.venv/bin/python
MODAL=.venv/bin/modal
PRED=adtest/prereg/predictions.json

[ -f "$PRED" ] || { echo "no $PRED: run adtest.predict first"; exit 1; }
want=$(cut -d' ' -f1 adtest/prereg/predictions.sha256)
got=$(shasum -a 256 "$PRED" | cut -d' ' -f1)
[ "$want" = "$got" ] || { echo "REFUSED: $PRED changed after it was hashed ($got != $want)"; exit 1; }
grep -q "$got" adtest/prereg/withdrawn.json \
  && { echo "REFUSED: $got is a WITHDRAWN pre-registration (adtest/prereg/withdrawn.json)"; exit 1; }
gh issue view 1 -R arnavpalawat/eeg-peri --comments | grep -q "$want" \
  || { echo "REFUSED: hash $want is not posted on issue #1 yet. Post it first:"
       echo "  gh issue comment 1 -R arnavpalawat/eeg-peri -b \"[krish-agent] adtest prereg sha256 $want\""; exit 1; }
"$PY" - <<'EOF'
import json, sys
from adtest.analyze import integrity
from adtest.common import sha256_bytes
from adtest.site.build import build_id, hash_tree
from pathlib import Path
raw = Path("adtest/prereg/predictions.json").read_bytes()
pred = json.loads(raw)
got = build_id(hash_tree(Path("adtest/site/build")))
if got != pred["inputs"]["site_build_id"]:
    sys.exit(f"REFUSED: site build {got} is not the pre-registered {pred['inputs']['site_build_id']}")
dev = integrity(pred, raw, sha256_bytes(raw), Path("adtest/site/build"))["deviations"]
if dev:
    sys.exit("REFUSED: changed since pre-registration:\n  - " + "\n  - ".join(dev))
print(f"preflight ok: predictions {pred['created_at']}, site build {got}")
EOF
"$PY" -m pytest adtest/tests -q -p no:cacheprovider

"$MODAL" deploy adtest/collector.py
"$MODAL" run adtest/collector.py::switch --no-off
url=$("$PY" -c "import modal; print(modal.Cls.from_name('legible-adtest', 'Site')().web.get_web_url())" 2>/dev/null || true)
echo
echo "Collecting. Point the ad at: ${url:-the https://...--legible-adtest.modal.run URL printed by the deploy above}"
echo "Stop collecting:  $MODAL run adtest/collector.py::switch --off"
echo "Take it down:     $MODAL app stop legible-adtest"
