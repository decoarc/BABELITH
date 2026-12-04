"""`babelith ui`: the local web interface (ADR 0009)."""

from __future__ import annotations

import typer

from babelith.cli.common import REPO_ROOT, fail, open_context, workspace_option
from babelith.domain.errors import BabelithError


def ui_command(
    ctx: typer.Context,
    no_browser: bool = typer.Option(False, "--no-browser", help="Não abre o navegador."),
    port: int | None = typer.Option(None, "--port", help="Porta (padrão: ui.port, 8765)."),
    install_shortcut: bool = typer.Option(
        False, "--install-shortcut", help="Cria o atalho BABELITH na Área de Trabalho e no Menu."
    ),
) -> None:
    """Abre a interface local no navegador (servidor só em 127.0.0.1)."""
    if install_shortcut:
        from babelith.ui.shortcut import install_shortcut as install

        try:
            for p in install(REPO_ROOT):
                typer.echo(f"atalho criado: {p}")
        except BabelithError as e:
            fail(e)
        return
    from babelith.ui.server import run_ui

    app_ctx = open_context(workspace_option(ctx))
    try:
        code = run_ui(app_ctx, open_browser_=not no_browser, port=port)
    except BabelithError as e:
        fail(e)
    raise typer.Exit(code)
