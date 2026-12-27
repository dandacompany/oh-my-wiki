"""The `omw` short-alias skill — a sibling skill dir whose name is `omw`, installed
alongside the canonical `oh-my-wiki` skill so `/omw` (Claude) and `$omw` (Codex)
resolve. No native alias frontmatter key exists; the short invocation requires a
real skill dir named `omw`. The alias forwards to oh-my-wiki (single source of rules).
"""
import shutil
from pathlib import Path

import pytest
import yaml

import scripts.agent_skills as ask

REPO = Path(__file__).resolve().parents[1]


def _frontmatter(text: str) -> dict:
    assert text.startswith("---")
    _, fm, _ = text.split("---", 2)
    return yaml.safe_load(fm)


# ── the alias writer ─────────────────────────────────────────────────────────

def test_install_alias_writes_omw_skill(tmp_path):
    dest = ask.install_alias_into_dir(tmp_path)
    skill = Path(dest) / "SKILL.md"
    assert skill.is_file()
    assert _frontmatter(skill.read_text(encoding="utf-8"))["name"] == "omw"


def test_alias_frontmatter_has_hint_and_forwarding(tmp_path):
    text = (Path(ask.install_alias_into_dir(tmp_path)) / "SKILL.md").read_text(encoding="utf-8")
    fm = _frontmatter(text)
    assert "argument-hint" in fm and fm["argument-hint"]  # subcommand/arg hint present
    desc = fm["description"].lower()
    # short-alias trigger tokens so $omw / /omw and auto-activation both fire
    assert "omw" in desc and "alias" in desc
    # body forwards to the canonical skill rather than duplicating its rules
    assert "oh-my-wiki" in text


def test_install_alias_is_idempotent(tmp_path):
    ask.install_alias_into_dir(tmp_path)
    ask.install_alias_into_dir(tmp_path)
    skills = list((tmp_path / "omw").glob("SKILL.md"))
    assert len(skills) == 1


# ── alias rides along with every install path ────────────────────────────────

def _assert_unique_skills(skills):
    by_name = {}
    for path in skills.rglob("SKILL.md"):
        name = _frontmatter(path.read_text(encoding="utf-8"))["name"]
        by_name.setdefault(name, []).append(path.relative_to(skills))
    assert by_name["omw"] == [Path("omw/SKILL.md")]
    assert all(len(paths) == 1 for paths in by_name.values())
    assert {"oh-my-wiki", *ask.op_skill_names(), *ask.role_skill_names()} <= by_name.keys()


def test_install_into_dir_real_bundle_has_unique_skills(tmp_path):
    assert ask.install_into_dir(tmp_path, repo_root=REPO)["ok"]
    _assert_unique_skills(tmp_path)


@pytest.mark.parametrize("agent", ["hermes", "claude"])
def test_install_real_bundle_has_unique_skills(tmp_path, monkeypatch, agent):
    monkeypatch.setitem(ask._SKILLS_DIR, agent, tmp_path)
    assert ask.install(agent, repo_root=REPO, use_skills_cli=False)["ok"]
    _assert_unique_skills(tmp_path)


def test_reinstall_heals_duplicate_alias(tmp_path):
    # v2.54.0 installed both the bundled stub and the sibling alias.
    shutil.copytree(REPO / "omw", tmp_path / "oh-my-wiki" / "omw")
    ask.install_alias_into_dir(tmp_path)
    user = tmp_path / "custom" / "SKILL.md"
    user.parent.mkdir()
    user.write_text("---\nname: custom\n---\n")
    original = user.read_bytes(), user.stat().st_mtime_ns

    def snapshot():
        return {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}

    assert ask.install_into_dir(tmp_path, repo_root=REPO)["ok"]
    _assert_unique_skills(tmp_path)
    healed = snapshot()
    assert ask.install_into_dir(tmp_path, repo_root=REPO)["ok"]
    assert snapshot() == healed
    assert (user.read_bytes(), user.stat().st_mtime_ns) == original


def test_install_into_dir_also_installs_alias(tmp_path):
    repo = tmp_path / "repo"
    (repo / "assets" / "omw").mkdir(parents=True)
    (repo / "assets" / "omw" / "example.txt").write_text("keep")
    (repo / "SKILL.md").write_text("x")
    dest = tmp_path / "skills"
    dest.mkdir()
    ask.install_into_dir(dest, repo_root=repo)
    assert (dest / "oh-my-wiki" / "SKILL.md").is_file()
    assert (dest / "oh-my-wiki" / "assets" / "omw" / "example.txt").read_text() == "keep"
    assert (dest / "omw" / "SKILL.md").is_file()


def test_install_copy_agent_installs_alias(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "SKILL.md").write_text("x")
    monkeypatch.setitem(ask._SKILLS_DIR, "hermes", tmp_path / "h" / "skills")
    r = ask.install("hermes", repo_root=repo)
    assert r["ok"]
    assert (tmp_path / "h" / "skills" / "omw" / "SKILL.md").is_file()
    assert r.get("alias_dest")  # additive key surfaces the alias location


def test_install_openclaw_restores_missing_alias_in_shared_catalog(tmp_path, monkeypatch):
    """A skills-manager prune may leave OMW's generated commands in the shared
    catalog while removing the untracked short alias. Re-running setup must
    restore both the canonical skill and alias as real, readable directories."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "SKILL.md").write_text("---\nname: oh-my-wiki\n---\n")
    shared = tmp_path / ".agents" / "skills"
    (shared / "omw-ingest").mkdir(parents=True)
    (shared / "omw-ingest" / "SKILL.md").write_text("stale")
    monkeypatch.setitem(ask._SKILLS_DIR, "openclaw", shared)

    result = ask.install("openclaw", repo_root=repo)

    assert result["ok"] and result["method"] == "copy"
    assert (shared / "oh-my-wiki" / "SKILL.md").is_file()
    assert (shared / "omw" / "SKILL.md").is_file()


def test_install_skills_cli_agent_still_installs_alias(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "SKILL.md").write_text("x")
    monkeypatch.setitem(ask._SKILLS_DIR, "codex", tmp_path / "c" / "skills")
    monkeypatch.setattr(shutil, "which", lambda b: "/bin/skills" if b == "skills" else None)
    class P:
        returncode = 0
        stdout = ""
    monkeypatch.setattr(ask.subprocess, "run", lambda cmd, **k: P())
    r = ask.install("codex", repo_root=repo, use_skills_cli=True)
    assert r["ok"] and r["method"] == "skills-cli"
    # even when the main skill went via skills-cli, the alias lands in the agent's skills dir
    assert (tmp_path / "c" / "skills" / "omw" / "SKILL.md").is_file()


# ── canonical skill also advertises the argument hint ────────────────────────

def test_canonical_skill_md_has_argument_hint():
    fm = _frontmatter((REPO / "SKILL.md").read_text(encoding="utf-8"))
    assert "argument-hint" in fm and fm["argument-hint"]
