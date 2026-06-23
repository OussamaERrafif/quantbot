from __future__ import annotations

from functools import lru_cache
from typing import Any

from jinja2 import Environment, PackageLoader, select_autoescape


@lru_cache(maxsize=1)
def _environment() -> Environment:
    return Environment(
        loader=PackageLoader("quantbot", "templates"),
        autoescape=select_autoescape(enabled_extensions=("j2",)),
        trim_blocks=True,
        lstrip_blocks=True,
    )


def render_template(template_name: str, context: dict[str, Any]) -> str:
    template = _environment().get_template(template_name)
    return template.render(**context).rstrip()


def render_terminal_describe(context: dict[str, Any]) -> str:
    return render_template("terminal_describe.j2", context)


def render_terminal_run(context: dict[str, Any]) -> str:
    return render_template("terminal_run.j2", context)


def render_terminal_universe(context: dict[str, Any]) -> str:
    return render_template("terminal_universe.j2", context)