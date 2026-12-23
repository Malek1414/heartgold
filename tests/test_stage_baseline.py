import pathlib, subprocess, tempfile
from heartgold.core import stage_baseline


def git(*a, cwd):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True).stdout


def test_baseline_stages_tracked_changes_and_new_source_only():
    with tempfile.TemporaryDirectory() as d:
        git("init", "-q", cwd=d)
        pathlib.Path(d, "a.js").write_text("1")
        git("add", "a.js", cwd=d)
        git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x", cwd=d)
        pathlib.Path(d, "a.js").write_text("2")                       # tracked change
        pathlib.Path(d, "new.js").write_text("3")                     # new source: staged
        pathlib.Path(d, "shot.png").write_bytes(b"\x89PNG")           # image: left alone
        pathlib.Path(d, ".claude/worktrees/w").mkdir(parents=True)
        pathlib.Path(d, ".claude/worktrees/w/x.js").write_text("4")   # agent worktree: left alone
        pathlib.Path(d, "vendor/lib").mkdir(parents=True)
        git("init", "-q", cwd=pathlib.Path(d, "vendor/lib"))
        pathlib.Path(d, "vendor/lib/y.js").write_text("5")            # nested repo: left alone
        stage_baseline(d, (".js",))
        staged = set(git("diff", "--cached", "--name-only", cwd=d).split())
        assert staged == {"a.js", "new.js"}
