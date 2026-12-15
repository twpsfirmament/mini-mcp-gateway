#!/bin/sh
# Builds the small repository the git backend is confined to (--repository).
set -eu

dir="${1:-demo-repo}"
if [ -d "$dir/.git" ]; then
    echo "$dir already exists"
    exit 0
fi

mkdir -p "$dir"
cd "$dir"
git init -q -b main
export GIT_AUTHOR_NAME=demo GIT_AUTHOR_EMAIL=demo@example.com
export GIT_COMMITTER_NAME=demo GIT_COMMITTER_EMAIL=demo@example.com

printf '# Demo repo\n\nA tiny repository for the git MCP server.\n' > README.md
git add README.md
git commit -q -m "Add README"

printf 'def add(a, b):\n    return a + b\n' > calc.py
git add calc.py
git commit -q -m "Add calc.py"

printf 'def add(a, b):\n    return a + b\n\n\ndef multiply(a, b):\n    return a * b\n' > calc.py
git commit -q -am "Add multiply"

echo "created $dir"
