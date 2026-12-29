#!/bin/sh
set -eu

trial_dir="$1"
state_dir="$2"
if [ "${3:-}" != "--publish-only" ]; then
    cd "$trial_dir/.."
    /usr/bin/python3 "$trial_dir/watch.py"
fi

snapshot=$(mktemp "$state_dir/.top-picks-trial.XXXXXX")
trap 'rm -f -- "$snapshot"' EXIT
cp -- "$trial_dir/result.json" "$snapshot"
mv -f -- "$snapshot" "$state_dir/top-picks-trial.json"
