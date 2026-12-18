"""Tests for pony_bridge.manifest.

Covers round-trip serialization, unknown-field preservation, validation
errors, and bridge discovery.
"""

import json

import pytest

from pony_bridge.manifest import (
    BridgeManifest,
    HeaderRef,
    LibraryRef,
    ManifestError,
    discover_bridges,
    read_manifest,
    write_manifest,
)


def make_manifest():
    return BridgeManifest(
        name="z",
        pony_primitive="LibZ",
        library=LibraryRef(link_name="z"),
        header=HeaderRef(name="zlib.h", source_path="/usr/include/zlib.h"),
        generated_files=["z.pony"],
    )


class TestRoundTrip:
    def test_write_and_read(self, tmp_path):
        path = tmp_path / "bridge.json"
        write_manifest(path, make_manifest())
        back = read_manifest(path)
        assert back.name == "z"
        assert back.pony_primitive == "LibZ"
        assert back.library.link_name == "z"
        assert back.header.name == "zlib.h"
        assert back.generated_at  # filled on write

    def test_preserves_unknown_fields(self, tmp_path):
        path = tmp_path / "bridge.json"
        m = make_manifest()
        m.extras["custom_field"] = "value"
        write_manifest(path, m)
        data = json.loads(path.read_text())
        assert data["custom_field"] == "value"
        back = read_manifest(path)
        assert back.extras["custom_field"] == "value"


class TestErrors:
    def test_missing_file(self, tmp_path):
        with pytest.raises(ManifestError):
            read_manifest(tmp_path / "nope.json")

    def test_invalid_json(self, tmp_path):
        path = tmp_path / "bridge.json"
        path.write_text("{not json")
        with pytest.raises(ManifestError):
            read_manifest(path)

    def test_missing_required_field(self, tmp_path):
        path = tmp_path / "bridge.json"
        path.write_text('{"name": "z"}')
        with pytest.raises(ManifestError):
            read_manifest(path)

    def test_future_schema(self, tmp_path):
        path = tmp_path / "bridge.json"
        path.write_text(json.dumps({
            "schema": 999,
            "name": "z",
            "pony_primitive": "LibZ",
            "library": {"link_name": "z"},
            "header": {"name": "z.h", "source_path": "/z.h"},
        }))
        with pytest.raises(ManifestError, match="newer"):
            read_manifest(path)


class TestDiscovery:
    def test_empty_dir(self, tmp_path):
        assert discover_bridges(tmp_path) == []

    def test_multiple_bridges(self, tmp_path):
        bridges = tmp_path / "bridges"
        for name in ("z", "ssl"):
            d = bridges / name
            d.mkdir(parents=True)
            m = BridgeManifest(
                name=name,
                pony_primitive="Lib" + name.capitalize(),
                library=LibraryRef(link_name=name),
                header=HeaderRef(name="h.h", source_path="/h.h"),
            )
            write_manifest(d / "bridge.json", m)
        found = discover_bridges(tmp_path)
        assert len(found) == 2
        assert sorted(n for n, _ in found) == ["ssl", "z"]

    def test_skips_corrupt_bridge(self, tmp_path):
        bridges = tmp_path / "bridges"

        good = bridges / "good"
        good.mkdir(parents=True)
        write_manifest(good / "bridge.json", BridgeManifest(
            name="good", pony_primitive="LibGood",
            library=LibraryRef(link_name="good"),
            header=HeaderRef(name="h.h", source_path="/h.h"),
        ))

        bad = bridges / "bad"
        bad.mkdir(parents=True)
        (bad / "bridge.json").write_text("not json")

        found = discover_bridges(tmp_path)
        assert len(found) == 1
        assert found[0][0] == "good"
