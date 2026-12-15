#!/usr/bin/env bash
# Re-render the README diagrams after editing docs/diagrams/*.mmd (Mermaid source).
# They are committed as PNGs because GitHub's Mermaid renderer sometimes fails to load.
set -euo pipefail
cd "$(dirname "$0")/.."
for f in docs/diagrams/*.mmd; do
  npx -y @mermaid-js/mermaid-cli -i "$f" -o "${f%.mmd}.png" -b white --size 1600 -s 2
done
