"""Every relative path in a config resolves against the config file's folder."""

import os

from scout import config, jars


def test_relative_jar_paths_resolve_against_the_config_folder(tmp_path, monkeypatch):
    cfg_dir = tmp_path / "configs"
    jar_dir = tmp_path / "qupath-jars" / "0.7.0"
    cfg_dir.mkdir()
    jar_dir.mkdir(parents=True)
    (jar_dir / "qupath-core-0.7.0.jar").write_bytes(b"x")
    cfg = cfg_dir / "sweep.json"
    cfg.write_text(
        '{"old": {"paths": ["../qupath-jars/0.7.0/*.jar"]},'
        ' "new": {"paths": ["../qupath-jars/0.7.0/*.jar"]},'
        ' "repos": [{"name": "r", "path": "../r"}]}'
    )
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    conf = config.load(str(cfg))

    assert jars.resolve(conf.old) == [str(jar_dir / "qupath-core-0.7.0.jar")]
    assert conf.repos[0].path == os.path.normpath(str(tmp_path / "r"))
