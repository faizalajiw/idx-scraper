#!/usr/bin/env bash
set -euo pipefail
umask 077

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
mkdir -p releases/git
exec 9>releases/deploy.lock
flock -n 9 || exit 0
export GIT_TERMINAL_PROMPT=0

main_commit() {
    local repo="$1" mirror="$2"
    if [[ ! -f "$mirror/HEAD" ]]; then
        git init --quiet --bare "$mirror"
    fi
    git --git-dir="$mirror" fetch --quiet --no-tags "https://github.com/faizalajiw/$repo.git" \
        '+refs/heads/main:refs/deploy/main'
    git --git-dir="$mirror" rev-parse --verify 'refs/deploy/main^{commit}'
}

env_value() {
    sed -n "s/^$1=//p" .env
}

compose() {
    local web="$1" api="$2"
    shift 2
    sudo -n env "WEB_TAG=$web" "API_TAG=$api" \
        "MARKET_LABS_WEB_CONTEXT=${web_context:-./web}" \
        "MARKET_LABS_API_CONTEXT=${api_context:-./api}" \
        docker compose "$@"
}

old_web=$(env_value WEB_TAG)
old_api=$(env_value API_TAG)
[[ "$old_web" =~ ^[a-f0-9]{7,40}$ && "$old_api" =~ ^[a-f0-9]{7,40}$ ]]

web_mirror="$PWD/releases/git/idx-web"
api_mirror="$PWD/releases/git/idx-scraper"
new_web=$(main_commit idx-web "$web_mirror")
new_api=$(main_commit idx-scraper "$api_mirror")

if [[ "$new_web" == "$old_web" && "$new_api" == "$old_api" ]]; then
    echo "Sea One already runs both main revisions."
    exit 0
fi

stage=$(mktemp -d "$PWD/releases/build.XXXXXXXX")
committed=false
switch_started=false
services=()
build_services=()
cleanup() {
    local result=$?
    trap - EXIT
    if [[ "$switch_started" == true && "$committed" == false ]]; then
        echo "Release verification failed; restoring $old_web and $old_api." >&2
        if ! compose "$old_web" "$old_api" up -d --no-deps --no-build --wait \
            --wait-timeout 180 "${services[@]}"; then
            echo "Rollback failed; inspect the market-labs Compose stack." >&2
        fi
    fi
    rm -rf -- "$stage"
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if [[ "$new_web" != "$old_web" ]]; then
    mkdir "$stage/web"
    git --git-dir="$web_mirror" archive "$new_web:web" | tar -xf - -C "$stage/web"
    cp Dockerfile.web "$stage/"
    web_context="$stage/web"
    build_services+=(web)
    services+=(web)
fi
if [[ "$new_api" != "$old_api" ]]; then
    mkdir "$stage/api"
    git --git-dir="$api_mirror" archive "$new_api" -- pyproject.toml README.md src sql \
        scripts/snapshot_cone_p10.py | tar -xf - -C "$stage/api"
    cp Dockerfile.api "$stage/"
    cp deploy_eod.py "$stage/api/"
    api_context="$stage/api"
    build_services+=(api)
    services+=(api eod)
fi

echo "Building idx-web main $new_web and idx-scraper main $new_api."
compose "$new_web" "$new_api" --parallel 2 build "${build_services[@]}"
if [[ "$new_web" != "$old_web" ]]; then
    sudo -n docker run --rm --network none --user nginx --entrypoint sh "market-labs-web:$new_web" \
        -c 'test -r /usr/share/nginx/html/logos/manifest.json && test -r /usr/share/nginx/html/logos/BBCA.png'
fi

switch_started=true
compose "$new_web" "$new_api" up -d --no-deps --no-build --wait --wait-timeout 180 "${services[@]}"
base_url="http://$(env_value MARKET_LABS_BIND_IP):$(env_value MARKET_LABS_PORT)"
for attempt in 1 2 3; do
    if python3 smoke.py "$base_url"; then
        break
    fi
    [[ "$attempt" -lt 3 ]] || exit 1
    sleep 5
done
eod_id=$(compose "$new_web" "$new_api" ps -q eod)
[[ "$(sudo -n docker inspect --format '{{.State.Running}} {{.RestartCount}}' "$eod_id")" == "true 0" ]]

sed -e "s/^WEB_TAG=.*/WEB_TAG=$new_web/" -e "s/^API_TAG=.*/API_TAG=$new_api/" .env > "$stage/release.env"
mv -- "$stage/release.env" .env
committed=true
echo "Deployed and verified web=$new_web api=$new_api."
