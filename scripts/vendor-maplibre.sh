#!/usr/bin/env bash
# Refresh the vendored MapLibre GL JS build from the npm registry.
# Usage: scripts/vendor-maplibre.sh 5.24.2
set -euo pipefail
VERSION="${1:?usage: $0 <maplibre-gl version>}"
DEST="$(cd "$(dirname "$0")/.." && pwd)/static/vendor/maplibre-gl"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
(cd "$WORK" && npm pack "maplibre-gl@${VERSION}" --silent >/dev/null && tar xzf "maplibre-gl-${VERSION}.tgz")
mkdir -p "$DEST"
cp "$WORK/package/dist/maplibre-gl.js" "$WORK/package/dist/maplibre-gl.css" "$DEST/"
cp "$WORK/package/LICENSE.txt" "$DEST/LICENSE.txt"
# Source maps are not shipped; drop the references so collectstatic can hash the files.
sed -i.bak '/^\/\/# sourceMappingURL=/d' "$DEST/maplibre-gl.js" && rm -f "$DEST/maplibre-gl.js.bak"
sed -i.bak 's|/\*# sourceMappingURL=[^*]*\*/||' "$DEST/maplibre-gl.css" && rm -f "$DEST/maplibre-gl.css.bak"
echo "$VERSION" > "$DEST/VERSION"
echo "Vendored maplibre-gl $VERSION into $DEST"
