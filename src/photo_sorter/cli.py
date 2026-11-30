from __future__ import annotations

from pathlib import Path

import typer

from . import library as lib
from .export import export_piles
from .takeout import scan

app = typer.Typer(no_args_is_help=True, help="Sort a Google Photos Takeout snapshot into piles.")

DATA = Path("data")
DbOpt = typer.Option(DATA / "library.db", help="Catalog database.")


@app.command()
def ingest(
    takeout: list[Path] = typer.Argument(..., exists=True, file_okay=False, help="Extracted Takeout folder(s)."),
    db: Path = DbOpt,
):
    """Catalog photos from extracted Takeout folders. Safe to re-run; sorting is kept."""
    items = scan(takeout, progress=lambda n: typer.echo(f"  scanned {n} files", err=True))
    conn = lib.connect(db)
    added, updated = lib.upsert_items(conn, items)
    missing = sum(not i.has_sidecar for i in items)
    typer.echo(f"{len(items)} photos/videos: {added} new, {updated} already known.")
    if missing:
        typer.echo(f"{missing} had no matching JSON sidecar; dates for those come from EXIF or file time.")


@app.command()
def serve(
    db: Path = DbOpt,
    cache: Path = typer.Option(DATA / "previews", help="Preview cache directory."),
    host: str = "127.0.0.1",
    port: int = 8765,
):
    """Open the sorting table in your browser."""
    import uvicorn

    from .server import create_app

    typer.echo(f"Sorting table at http://{host}:{port}/")
    uvicorn.run(create_app(db, cache), host=host, port=port, log_level="warning")


@app.command()
def export(
    out: Path = typer.Argument(..., file_okay=False, help="Folder to write one subfolder per pile into."),
    db: Path = DbOpt,
    copy: bool = typer.Option(False, help="Copy files instead of hardlinking."),
):
    """Write each pile to a folder. Pass-for-now and Never piles are not exported."""
    counts = export_piles(lib.connect(db), out, copy=copy)
    for name, n in counts.items():
        typer.echo(f"{n:6d}  {name}")
