#!/usr/bin/env bash
# One shot: make the demo's draft on a store, point the live site's /api/site/* at it, build /loop/, deploy.
#
#   WHOP_API_KEY=... scripts/site-demo-setup.sh designforge   # DesignForge, with its owner's key
#   scripts/site-demo-setup.sh ours                           # fallback: our own test store (key from .env.local)
#
# Options (after the store):
#   --no-deploy   make the draft and print what it would set (names and ids, never the key); change nothing on Netlify
#   --reuse       skip making a new draft: reuse /tmp/loop-out/<run>/site_patch.json from an earlier run
#   --site NAME   the Netlify project (default legibleperi, or $NETLIFY_SITE)
#   --passcode P  also set SITE_DEMO_PASSCODE (writes then need it; the card asks once)
#
# The key comes only from WHOP_API_KEY in the environment (or WHOP_API_KEY in .env.local for `ours`), never from an
# argument, and is never printed. It goes to Netlify as a secret, Functions scope only. Needs `npx netlify-cli login`.
set -euo pipefail

STORE="${1:-}"
case "$STORE" in
  designforge) RUN=designforge-demo ;;
  ours) RUN=legible-demo ;;
  *) echo "usage: [WHOP_API_KEY=...] $0 <designforge|ours> [--no-deploy] [--reuse] [--site NAME] [--passcode P]" >&2; exit 2 ;;
esac
shift
DEPLOY=1 REUSE=0 SITE="${NETLIFY_SITE:-legibleperi}" PASSCODE=""
while [ $# -gt 0 ]; do
  case "$1" in
    --no-deploy) DEPLOY=0 ;;
    --reuse) REUSE=1 ;;
    --site) SITE="$2"; shift ;;
    --passcode) PASSCODE="$2"; shift ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
  shift
done

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
RUNS="${LOOP_RUNS_DIR:-/tmp/loop-out}"
PATCH="$RUNS/$RUN/site_patch.json"
PY="${PYTHON:-}"
if [ -z "$PY" ]; then
  for c in "$ROOT/.venv/bin/python" "$ROOT/../../../.venv/bin/python" python3; do  # worktrees sit 3 levels down
    if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi
  done
fi

# The key: the environment, else (ours only) .env.local. Never echoed.
KEY="${WHOP_API_KEY:-}"
if [ -z "$KEY" ] && [ "$STORE" = ours ]; then
  for f in "$ROOT/.env.local" "$ROOT/../../../.env.local"; do
    [ -f "$f" ] && KEY="$(sed -n 's/^[[:space:]]*\(export[[:space:]]*\)\{0,1\}WHOP_API_KEY=//p' "$f" | head -1 | tr -d "\"'")" && [ -n "$KEY" ] && break
  done
fi
if [ -z "$KEY" ]; then echo "WHOP_API_KEY is not set (put the store owner's key in your shell)." >&2; exit 2; fi

# 1. The draft (a new Whop build; nothing goes live until someone clicks Accept).
if [ "$REUSE" = 1 ] && [ -f "$PATCH" ]; then
  echo "reusing $PATCH"
else
  echo "making the draft on $STORE ..."
  if [ "$STORE" = designforge ]; then
    # .env.local's WHOP_COMPANY_ID is OUR company and would make whopsite refuse DesignForge: name DesignForge's.
    WHOP_API_KEY="$KEY" WHOP_COMPANY_ID=biz_91ZZYV3TtsC33f "$PY" -m loop.site_demo --store designforge --runs-dir "$RUNS"
  else
    WHOP_API_KEY="$KEY" "$PY" -m loop.site_demo --store ours --runs-dir "$RUNS"
  fi
fi
[ -f "$PATCH" ] || { echo "no $PATCH: the draft was not made" >&2; exit 1; }

# 2. The ids, from the patch.
IDS="$("$PY" -c 'import json,sys
p=json.load(open(sys.argv[1]))
v=[p.get("app_id") or "",p.get("draft_build_id") or "",p.get("before_build_id") or "",(p.get("base_url") or "").rstrip("/")+"/",((p.get("edits") or [{}])[0].get("find") or "")]
if not all(v[:3]) or v[1]==v[2]: sys.exit("incomplete patch: %r" % v[:4])
print("\t".join(x.replace("\t"," ") for x in v))' "$PATCH")"
IFS=$'\t' read -r APP DRAFT ORIGINAL URL FIND <<<"$IDS"
FIX_TEXT="Includes 3 team seats."

echo
echo "Netlify project: $SITE (Functions scope)"
echo "  SITE_DEMO_WHOP_API_KEY   (secret, not shown)"
echo "  SITE_DEMO_APP_ID         $APP"
echo "  SITE_DEMO_DRAFT_BUILD    $DRAFT"
echo "  SITE_DEMO_ORIGINAL_BUILD $ORIGINAL"
echo "  SITE_DEMO_URL            $URL"
echo "  SITE_DEMO_FIX_TEXT       $FIX_TEXT"
echo "  SITE_DEMO_FIX_FIND       $FIND"
[ -n "$PASSCODE" ] && echo "  SITE_DEMO_PASSCODE       (set, not shown)"
echo "  SITE_DEMO_OFF            0"
echo "/loop/ build: NEXT_PUBLIC_OWNER_API=/api/site NEXT_PUBLIC_DEMO_RUN=$RUN"
if [ "$DEPLOY" = 0 ]; then echo; echo "--no-deploy: nothing set, nothing deployed."; exit 0; fi

# 3. Env vars on Netlify. The key is a secret (not readable back), production + previews, Functions only.
NL=(npx --yes netlify-cli)
setv() { "${NL[@]}" env:set "$1" "$2" --site "$SITE" --scope functions --force "${@:3}" >/dev/null; echo "set $1"; }
setv SITE_DEMO_WHOP_API_KEY "$KEY" --secret --context production deploy-preview branch-deploy
setv SITE_DEMO_APP_ID "$APP"
setv SITE_DEMO_DRAFT_BUILD "$DRAFT"
setv SITE_DEMO_ORIGINAL_BUILD "$ORIGINAL"
setv SITE_DEMO_URL "$URL"
setv SITE_DEMO_FIX_TEXT "$FIX_TEXT"
setv SITE_DEMO_FIX_FIND "$FIND"
setv SITE_DEMO_OFF 0
if [ -n "$PASSCODE" ]; then setv SITE_DEMO_PASSCODE "$PASSCODE" --secret --context production deploy-preview branch-deploy; fi

# 4. The whole site, with /loop/ pointing its Accept card at /api/site (POLLY_LOOK_HERE.md, "Demo tab on the live site").
(cd viz && LEGIBLE_VIZ_BASE=/loop NEXT_PUBLIC_SITE_URL=/ NEXT_PUBLIC_OWNER_API=/api/site NEXT_PUBLIC_DEMO_RUN="$RUN" npx next build)
LEGIBLE_SCAN_API=/api LEGIBLE_DEMO_URL=/loop/ npm run build -w @legible/site
node site/src/agent-replay/build.ts -o mcp/site
npm --prefix web run build -- --base=/app/ --outDir=../mcp/site/app --emptyOutDir
rm -rf mcp/site/loop && cp -R viz/out mcp/site/loop
"${NL[@]}" deploy --prod --no-build --filter @legible/mcp --dir mcp/site --site "$SITE"
echo
echo "Live: https://$SITE.netlify.app/loop/ -> Demo -> Accept. Kill switch: npx netlify-cli env:set SITE_DEMO_OFF 1 --site $SITE, then redeploy."
