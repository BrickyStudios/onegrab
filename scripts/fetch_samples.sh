#!/usr/bin/env bash
# Download public OneNote sample files (msiemens/onenote.rs test data, MPL-2.0) into tests/samples/.
# They are NOT committed (see .gitignore); tests that need them skip when the folder is missing.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p tests/samples
base="repos/msiemens/onenote.rs/git/trees/master?recursive=1"
gh api "$base" -q '.tree[]|select(.path|startswith("crates/parser/tests/samples/joplin/Notebook created on OneNote App/"))|select(.type=="blob")|.path' |
while IFS= read -r p; do
  rel="${p#crates/parser/tests/samples/joplin/}"
  mkdir -p "tests/samples/$(dirname "$rel")"
  curl -fsSL "https://raw.githubusercontent.com/msiemens/onenote.rs/master/$(python3 -c 'import sys,urllib.parse;print(urllib.parse.quote(sys.argv[1]))' "$p")" -o "tests/samples/$rel"
done
curl -fsSL "https://raw.githubusercontent.com/msiemens/onenote.rs/master/crates/parser/tests/samples/handwriting_recognition.one" -o tests/samples/handwriting_recognition.one
echo "samples:"; find tests/samples -type f | sort
