from pathlib import Path

from api.storage import default_dir


def test_plain_checkout_uses_its_own_var_data(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    assert default_dir(tmp_path) == tmp_path / "var" / "data"


def test_linked_worktree_uses_main_checkout(tmp_path: Path) -> None:
    main = tmp_path / "main"
    gitdir = main / ".git" / "worktrees" / "wt"
    gitdir.mkdir(parents=True)
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {gitdir}\n", encoding="utf-8")
    assert default_dir(wt) == (main / "var" / "data").resolve()


def test_relative_gitdir_resolves_from_the_worktree(tmp_path: Path) -> None:
    (tmp_path / "main" / ".git" / "worktrees" / "wt").mkdir(parents=True)
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text("gitdir: ../main/.git/worktrees/wt\n", encoding="utf-8")
    assert default_dir(wt) == (tmp_path / "main" / "var" / "data").resolve()


def test_unparsable_git_file_falls_back(tmp_path: Path) -> None:
    (tmp_path / ".git").write_text("junk\n", encoding="utf-8")
    assert default_dir(tmp_path) == tmp_path / "var" / "data"


def test_separate_git_dir_falls_back(tmp_path: Path) -> None:
    gitdir = tmp_path / "elsewhere" / "repo.git" / "worktrees" / "wt"  # common dir is not named .git
    gitdir.mkdir(parents=True)
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {gitdir}\n", encoding="utf-8")
    assert default_dir(wt) == wt / "var" / "data"
