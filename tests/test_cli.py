"""Tests for pony_bridge.cli.

Exercises the full stack (parse → emit → manifest) through the CLI's main()
entry point against a temporary project directory. No subprocess, no real
filesystem side effects outside tmp_path.
"""

from pathlib import Path
import json

from pony_bridge.cli import main
from pony_bridge.frontends import ResolvedTarget


def write_header(tmp_path: Path, name: str = "test.h") -> Path:
    h = tmp_path / name
    h.write_text("""
#define VERSION 1

int simple_add(int a, int b);
""")
    return h


class TestAdd:
    def test_add_creates_bridge(self, tmp_path):
        header = write_header(tmp_path)
        rc = main(["add", "simple", "--header", str(header),
                   "--project-root", str(tmp_path)])
        assert rc == 0
        assert (tmp_path / "bridges" / "simple" / "simple.pony").is_file()
        assert (tmp_path / "bridges" / "simple" / "bridge.json").is_file()

    def test_add_refuses_existing_without_force(self, tmp_path):
        header = write_header(tmp_path)
        main(["add", "simple", "--header", str(header),
              "--project-root", str(tmp_path)])
        rc = main(["add", "simple", "--header", str(header),
                   "--project-root", str(tmp_path)])
        assert rc == 1

    def test_add_with_force_overwrites(self, tmp_path):
        header = write_header(tmp_path)
        main(["add", "simple", "--header", str(header),
              "--project-root", str(tmp_path)])
        rc = main(["add", "simple", "--header", str(header),
                   "--project-root", str(tmp_path), "--force"])
        assert rc == 0

    def test_add_rejects_path_separator_in_name(self, tmp_path):
        header = write_header(tmp_path)
        rc = main(["add", "bad/name", "--header", str(header),
                   "--project-root", str(tmp_path)])
        assert rc == 1

    def test_add_missing_header(self, tmp_path):
        rc = main(["add", "simple",
                   "--header", str(tmp_path / "nonexistent.h"),
                   "--project-root", str(tmp_path)])
        assert rc == 1

    def test_frontend_spec_routes_to_resolver(self, tmp_path, monkeypatch):
        header = write_header(tmp_path)
        seen = {}

        def fake_frontend(spec="", **opts):
            seen["spec"] = spec
            return ResolvedTarget(
                header_path=header,
                link_name="fake",
                notes=["fake frontend"],
            )

        monkeypatch.setattr("pony_bridge.cli.get_frontend", lambda name: fake_frontend)
        rc = main(["add", "fake", "--frontend", "python", "--spec", "3.14",
                   "--project-root", str(tmp_path)])
        assert rc == 0
        assert seen["spec"] == "3.14"
        manifest = json.loads(
            (tmp_path / "bridges" / "fake" / "bridge.json").read_text()
        )
        assert manifest["library"]["link_name"] == "fake"
        assert manifest["platform_notes"] == ["fake frontend"]


class TestList:
    def test_empty(self, tmp_path, capsys):
        rc = main(["list", "--project-root", str(tmp_path)])
        assert rc == 0
        assert "No bridges found" in capsys.readouterr().out

    def test_lists_bridges(self, tmp_path, capsys):
        header = write_header(tmp_path)
        main(["add", "simple", "--header", str(header),
              "--project-root", str(tmp_path)])
        capsys.readouterr()  # clear prior output
        rc = main(["list", "--project-root", str(tmp_path)])
        assert rc == 0
        out = capsys.readouterr().out
        assert "simple" in out
        assert "LibSimple" in out


class TestRemove:
    def test_remove_with_force(self, tmp_path):
        header = write_header(tmp_path)
        main(["add", "simple", "--header", str(header),
              "--project-root", str(tmp_path)])
        rc = main(["remove", "simple",
                   "--project-root", str(tmp_path), "--force"])
        assert rc == 0
        assert not (tmp_path / "bridges" / "simple").exists()

    def test_remove_nonexistent(self, tmp_path):
        rc = main(["remove", "missing",
                   "--project-root", str(tmp_path), "--force"])
        assert rc == 1
