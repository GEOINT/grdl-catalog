"""
grdl_catalog.cli.main — Command-line interface for grdl-catalog.
"""

from pathlib import Path

import click


@click.group()
def main() -> None:
    """GRDL Artifact Catalog CLI."""


@main.command()
@click.option("--host", default="0.0.0.0", help="Binding host.")
@click.option("--port", default=8000, help="Binding port.")
@click.option(
    "--root", default=".", type=click.Path(exists=True), help="Catalog root directory."
)
@click.option(
    "--ssl-key", type=click.Path(exists=True), help="Path to SSL private key."
)
@click.option(
    "--ssl-cert", type=click.Path(exists=True), help="Path to SSL certificate."
)
def serve(
    host: str, port: int, root: str, ssl_key: str | None, ssl_cert: str | None
) -> None:
    """Start the grdl-catalog server."""
    import uvicorn

    from grdl_catalog.server.app import create_app

    app = create_app(Path(root))
    uvicorn.run(app, host=host, port=port, ssl_keyfile=ssl_key, ssl_certfile=ssl_cert)


@main.command()
@click.argument("root", type=click.Path())
def init(root: str) -> None:
    """Initialize a new catalog directory."""
    path = Path(root)
    path.mkdir(parents=True, exist_ok=True)
    (path / "blobs").mkdir(exist_ok=True)
    (path / "wal").mkdir(exist_ok=True)

    catalog_yaml = path / "catalog.yaml"
    if not catalog_yaml.exists():
        with open(catalog_yaml, "w", encoding="utf-8") as f:
            f.write(
                "catalog_meta:\n"
                "  format_version: 1\n"
                "  type: grdl-catalog-index\n"
                "  next_id: 1\n"
                "components: {}\n"
                "artifacts: []\n"
                "remote_versions: []\n"
            )

    click.echo(f"Initialized grdl-catalog at {path.absolute()}")


@main.command()
@click.option("--root", default=".", type=click.Path(exists=True))
@click.argument("component_id")
@click.argument("version")
@click.argument("artifact_path", type=click.Path(exists=True))
@click.option("--name", required=True)
@click.option("--description", required=True)
@click.option("--category", required=True)
@click.option("--modalities", help="Comma-separated modalities.")
def publish(
    root: str,
    component_id: str,
    version: str,
    artifact_path: str,
    name: str,
    description: str,
    category: str,
    modalities: str | None,
) -> None:
    """Publish a component to the local catalog."""
    from grdl_catalog.core.manager import CatalogManager

    manager = CatalogManager(Path(root))
    mod_list = modalities.split(",") if modalities else []

    with open(artifact_path, "rb") as f:
        manager.publish(
            component_id=component_id,
            version=version,
            stream=f,
            name=name,
            description=description,
            category=category,
            modalities=mod_list,
        )

    click.echo(f"Published {component_id} v{version}")


@main.command()
@click.option(
    "--root", default=".", type=click.Path(), help="Target curated catalog directory."
)
@click.option(
    "--config",
    required=True,
    type=click.Path(exists=True),
    help="YAML config defining upstream catalog sources.",
)
def curate(root: str, config: str) -> None:
    """Curate and merge upstream catalogs into a single local catalog."""
    from grdl_catalog.core.curator import CatalogCurator
    from grdl_catalog.core.manager import CatalogManager

    manager = CatalogManager(Path(root))
    curator = CatalogCurator.from_yaml_config(manager, Path(config))
    report = curator.curate()
    click.echo(
        f"Curated {report.artifacts_merged} artifacts "
        f"({report.blobs_copied} blobs copied, {report.artifacts_skipped} skipped, "
        f"{len(report.errors)} errors)"
    )


if __name__ == "__main__":
    main()
