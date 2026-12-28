"""Git bundles for disposable machines without a Git executable."""

import time
import zipfile

from dulwich.bundle import create_bundle_from_repo, read_bundle, write_bundle
from dulwich.index import commit_tree
from dulwich.object_store import iter_tree_contents
from dulwich.objects import Blob, Commit
from dulwich.repo import MemoryRepo

from .workspace import validate


def open_bundle(folder):
    repo = MemoryRepo()
    with (folder / "history.bundle").open("rb") as src, read_bundle(src) as bundle:
        bundle.store_objects(repo.object_store)
        ref = bundle.references.get(b"refs/heads/main", bundle.references.get(b"HEAD"))
        if not ref:
            raise ValueError("Missing main branch")
        repo.refs[b"refs/heads/main"] = ref
    return repo, ref


def checkout(folder, expected=None):
    repo, head = open_bundle(folder)
    if expected and head.decode() != expected:
        raise ValueError("Git revision mismatch")
    files = {
        entry.path.decode(): repo[entry.sha].data.decode()
        for entry in iter_tree_contents(repo.object_store, repo[head].tree)
    }
    with zipfile.ZipFile(folder / "source.zip") as z:
        if files != {n: z.read(n).decode() for n in z.namelist()}:
            raise ValueError("Git and source archive differ")
    return validate(files) if "project.json" in files else files


def save(root, key, files, html, parent=None):
    if "project.json" in files:
        validate(files)
    else:
        from .artifacts import FILES

        if set(files) != set(FILES):
            raise ValueError("Invalid legacy project")
    repo, head = open_bundle(parent) if parent else (MemoryRepo(), None)
    target = root / key
    target.mkdir(parents=True, exist_ok=False)
    blobs = []
    with zipfile.ZipFile(target / "source.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in sorted(files.items()):
            z.writestr(name, body)
            blob = Blob.from_string(body.encode())
            repo.object_store.add_object(blob)
            blobs.append((name.encode(), blob.id, 0o100644))
    commit = Commit()
    commit.author = commit.committer = b"Atoms <project@localhost>"
    commit.commit_time = commit.author_time = int(time.time())
    commit.commit_timezone = commit.author_timezone = 0
    commit.parents = [head] if head else []
    commit.tree = commit_tree(repo.object_store, blobs)
    commit.message = b"Application snapshot\n"
    repo.object_store.add_object(commit)
    repo.refs[b"refs/heads/main"] = commit.id
    repo.refs.set_symbolic_ref(b"HEAD", b"refs/heads/main")
    with (target / "history.bundle").open("wb") as f:
        write_bundle(
            f, create_bundle_from_repo(repo, refs=[b"refs/heads/main", b"HEAD"], version=2)
        )
    (target / "preview.html").write_bytes(html.encode())
    checkout(target, commit.id.decode())
    return commit.id.decode()
