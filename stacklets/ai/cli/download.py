"""stack ai download <model> — download a model from HuggingFace."""

HELP = "Download model from HuggingFace (oMLX only)"

from pathlib import Path

from stack.own_service import own_service_url

# oMLX defaults — download works even without stack.toml
_DEFAULT_URL = own_service_url(42060)


def run(args, stacklet, config):
    if not args:
        return {
            "error": "Usage: stack ai download <repo_id>\n"
                     "Example: stack ai download mlx-community/gemma-4-26b-a4b-it-4bit"
        }

    model_id = args[0]

    from ..backend import ensure_model, _load_ai_config
    from ..omlx import managed_key

    instance_dir = Path(config.get("instance_dir", "."))
    ai_cfg = _load_ai_config(instance_dir)

    # Fall back to managed oMLX defaults when stack.toml is missing or unconfigured
    if not ai_cfg.get("openai_url"):
        ai_cfg.setdefault("openai_url", f"{_DEFAULT_URL}/v1")
        ai_cfg.setdefault("openai_key", managed_key(config["data_dir"]))
        ai_cfg.setdefault("provider", "managed")

    return ensure_model(instance_dir, model_id, interactive=True, ai_cfg=ai_cfg)
