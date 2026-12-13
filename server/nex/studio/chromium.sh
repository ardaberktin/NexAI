#!/bin/sh
# Chromium inherits only its Playwright pipe. The parent mediates public reads.
set -eu
exec /usr/bin/bwrap --unshare-all --die-with-parent --new-session \
  --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
  --ro-bind-try /etc/fonts /etc/fonts --ro-bind-try /var/cache/fontconfig /var/cache/fontconfig \
  --ro-bind "$NEX_CHROMIUM_DIR" /browser --dev /dev --proc /proc --tmpfs /tmp \
  --clearenv --setenv HOME /tmp --setenv LANG C.UTF-8 --chdir /tmp \
  -- /browser/chrome-headless-shell "$@"
