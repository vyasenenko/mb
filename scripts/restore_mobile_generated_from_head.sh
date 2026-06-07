#!/bin/sh
set -eu
cd "$(dirname "$0")/.."

git checkout HEAD -- \
  mobile/.dart_tool/extension_discovery/README.md \
  mobile/.dart_tool/extension_discovery/devtools.json \
  mobile/.dart_tool/extension_discovery/vs_code.json \
  mobile/.dart_tool/package_config.json \
  mobile/.dart_tool/package_graph.json \
  mobile/.dart_tool/version \
  mobile/.flutter-plugins-dependencies

git diff --exit-code -- \
  mobile/.dart_tool/extension_discovery/README.md \
  mobile/.dart_tool/extension_discovery/devtools.json \
  mobile/.dart_tool/extension_discovery/vs_code.json \
  mobile/.dart_tool/package_config.json \
  mobile/.dart_tool/package_graph.json \
  mobile/.dart_tool/version \
  mobile/.flutter-plugins-dependencies
