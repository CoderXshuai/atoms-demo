#!/bin/bash
set -eu
cd "$(dirname "$0")"
root="/var/tmp/atoms-v2-$UID"
modules="${1:-installed}"
if [[ $# == 0 && -f "$root/default-module" ]];then modules=$(cat "$root/default-module");fi
[[ "$modules" =~ ^(installed|[a-f0-9]{24})$ ]]
test "$(stat -c %u "$root")" = "$UID"
export PATH=/usr/bin:/bin
ulimit -c 0 -n 2048
ulimit -u 1024
ulimit -f 320000
exec "$root/bwrap" --die-with-parent --new-session --unshare-all --clearenv \
  --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib64 /lib64 --symlink usr/bin /bin \
  --ro-bind /etc/passwd /etc/passwd --ro-bind /etc/group /etc/group --ro-bind /etc/ld.so.cache /etc/ld.so.cache \
  --proc /proc --dev /dev --size 1073741824 --tmpfs /tmp --dir /tmp/app --chdir /tmp/app \
  --ro-bind "$root/$(test "$modules" = installed && echo deps || echo "$modules/deps")" /deps --ro-bind "$root/$modules/node_modules" /tmp/app/frontend/node_modules \
  --ro-bind "$root/checks/node_modules" /tmp/app/checks/node_modules \
  --ro-bind "$PWD/contract.py" /tmp/app/contract.py --ro-bind "$PWD/qa_script.py" /tmp/app/qa_script.py --ro-bind "$PWD/box.py" /tmp/app/box.py --ro-bind "$PWD/probe.py" /tmp/app/probe.py --ro-bind "$PWD/browser.mjs" /tmp/app/checks/browser.mjs \
  --ro-bind "$PWD/integrity.mjs" /tmp/app/checks/integrity.mjs \
  --ro-bind "$PWD/preview-document.mjs" /tmp/app/checks/preview-document.mjs \
  --ro-bind "$PWD/preview-qa.mjs" /tmp/app/checks/preview-qa.mjs \
  --ro-bind "$PWD/style.mjs" /tmp/app/checks/style.mjs \
  --setenv HOME /tmp --setenv PATH /usr/bin:/bin --setenv LANG C.UTF-8 --setenv PYTHONPATH /deps \
  --setenv PYTHONDONTWRITEBYTECODE 1 --setenv ATOMS_LIB /deps python3 box.py
