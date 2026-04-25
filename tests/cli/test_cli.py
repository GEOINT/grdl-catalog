from click.testing import CliRunner

from grdl_catalog.cli.main import main


def test_cli_init(tmp_path):
    runner = CliRunner()
    root = tmp_path / "my_cat"
    result = runner.invoke(main, ["init", str(root)])
    assert result.exit_code == 0
    assert "Initialized" in result.output
    assert (root / "catalog.yaml").exists()
    assert (root / "blobs").exists()
    assert (root / "wal").exists()


def test_cli_publish(tmp_path):
    runner = CliRunner()
    root = tmp_path / "cat"
    runner.invoke(main, ["init", str(root)])

    artifact = tmp_path / "test.whl"
    artifact.write_text("dummy")

    result = runner.invoke(
        main,
        [
            "publish",
            "--root",
            str(root),
            "cli.comp",
            "2.0.0",
            str(artifact),
            "--name",
            "CLI",
            "--description",
            "D",
            "--category",
            "C",
        ],
    )
    assert result.exit_code == 0
    assert "Published cli.comp v2.0.0" in result.output

    # Verify it exists in catalog.yaml
    import yaml

    with open(root / "catalog.yaml") as f:
        data = yaml.safe_load(f)
        assert "cli.comp" in data["components"]
