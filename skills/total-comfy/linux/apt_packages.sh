#!/usr/bin/env bash
# apt packages on the container root, which a new pod resets: Xvfb + Mesa + X11 libs for UltraTex OpenGL
# and headless Blender; libopengl0 for pymeshlab (Retopology). init.sh runs this once per container.
set -euo pipefail

MARK=/var/tmp/3ho-apt-packages.done
SUDO="${SUDO:-sudo}"

command -v apt-get >/dev/null 2>&1 || exit 0
$SUDO apt-get update
$SUDO apt-get install -y xvfb libgl1 libgl1-mesa-dri libegl1 libopengl0 \
  libxrender1 libxi6 libxkbcommon0 libsm6 libice6 libxfixes3 libxcursor1 libxinerama1
touch "$MARK"
