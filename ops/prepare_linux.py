"""Install pinned Linux tools and lock-file dependencies without changing WSL settings."""

import shutil
import sys
import tarfile
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "backend"))
from app.packages import linux, node, prepare  # noqa: E402
from app.workspace import base  # noqa: E402

work = root / "backend/.atoms"
work.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=work) as tmp:
    p = Path(tmp)
    for name in ("package.json", "package-lock.json"):
        shutil.copyfile(root / "backend/checks" / name, p / name)
    node(p)
    with tarfile.open(p / "checks.tar", "w") as z:
        z.add(p / "node_modules", "node_modules")
    linux(
        p,
        """set -eu
umask 077
root=/var/tmp/atoms-v2-$UID
mkdir -p "$root"
test "$(stat -c %u "$root")" = "$UID"
test ! -L "$root"
mkdir -p "$root/checks"
tar xf checks.tar -C "$root/checks"
if command -v bwrap >/dev/null;then cp "$(command -v bwrap)" "$root/bwrap"
elif ! test -x "$root/bwrap";then
    apt-get download bubblewrap || apt-get download bubblewrap=0.9.0-1build1
    dpkg-deb -x bubblewrap_*.deb unpacked
    cp unpacked/usr/bin/bwrap "$root/bwrap"
fi
chmod 700 "$root/bwrap"
node -e "if(Number(process.versions.node.split('.')[0])<22)process.exit(1)"
""",
    )
    name = prepare(base())
    linux(p, "set -e;cd /var/tmp/atoms-v2-$UID; echo " + name + " > default-module")
    print("Linux runtime is ready")
