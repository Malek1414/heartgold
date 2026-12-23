import pathlib, subprocess, tempfile
from heartgold.core import link_deps


def git(*a, cwd):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True).stdout


def test_worktree_gets_dependency_links_kept_out_of_git():
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as w:
        git("init", "-q", cwd=d)
        pathlib.Path(d, "app/src").mkdir(parents=True)
        pathlib.Path(d, "app/src/a.js").write_text("1")
        git("add", ".", cwd=d)
        git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x", cwd=d)
        pathlib.Path(d, "app/node_modules/pkg").mkdir(parents=True)        # installed, untracked
        pathlib.Path(d, "app/node_modules/pkg/index.js").write_text("2")
        wt = pathlib.Path(w) / "wt"
        git("worktree", "add", "-q", "--detach", str(wt), cwd=d)
        linked = link_deps(d, wt)
        assert [p.as_posix() for p in linked] == ["app/node_modules"]
        assert (wt / "app/node_modules/pkg/index.js").read_text() == "2"
        git("add", "-A", cwd=wt)                                            # a commit in the worktree
        assert "node_modules" not in git("diff", "--cached", "--name-only", cwd=wt)
        git("clean", "-fdq", cwd=wt)                                        # heartgold's reset keeps it
        assert (wt / "app/node_modules").is_symlink()
