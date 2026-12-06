"""`babelith desktop`: open the local UI in its own native window."""

from __future__ import annotations

import typer

from babelith.cli.common import REPO_ROOT, fail, open_context, workspace_option
from babelith.domain.errors import BabelithError


def desktop_command(
    ctx: typer.Context,
    install_shortcut: bool = typer.Option(
        False,
        "--install-shortcut",
        help="Cria o atalho BABELITH Desktop na Área de Trabalho e no Menu.",
    ),
) -> None:
    """Abre o BABELITH em uma janela desktop."""
    if install_shortcut:
        from babelith.ui.shortcut import install_shortcut as install

        try:
            for path in install(REPO_ROOT, command="desktop"):
                typer.echo(f"atalho criado: {path}")
        except BabelithError as e:
            fail(e)
        return
    from babelith.ui.desktop import run_desktop

    try:
        code = run_desktop(open_context(workspace_option(ctx)))
    except BabelithError as e:
        fail(e)
    raise typer.Exit(code)
