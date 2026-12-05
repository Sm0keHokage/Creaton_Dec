import logging
from string import Template
from typing import Any, Dict, Optional
from jinja2 import (
    Environment,
    BaseLoader,
    TemplateSyntaxError,
    UndefinedError,
    StrictUndefined,
)
from app.exceptions import LLMGatewayError

logger = logging.getLogger(__name__)


class PromptRenderError(LLMGatewayError):
    pass


_jinja_env = Environment(
    loader=BaseLoader(),
    undefined=StrictUndefined,
    autoescape=False,
)


def render_prompt(
    template_content: str,
    variables: Optional[Dict[str, Any]] = None,
) -> str:
    # поддерживаем и $var из старых промптов, и {{ var }} / {% for %} из jinja
    vars_ = variables or {}

    try:
        template_content = Template(template_content).safe_substitute(vars_)
    except Exception as e:
        logger.warning(f"string.Template substitution warning: {e}")

    try:
        template = _jinja_env.from_string(template_content)
        return template.render(**vars_)
    except UndefinedError as e:
        raise PromptRenderError(
            f"Missing variable in prompt template: {e}"
        )
    except TemplateSyntaxError as e:
        raise PromptRenderError(
            f"Invalid prompt template syntax: {e}"
        )
    except Exception as e:
        logger.error(f"Prompt render error: {e}")
        raise PromptRenderError(f"Prompt render failed: {e}")