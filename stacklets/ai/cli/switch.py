"""stack ai switch <target>: choose the AI server the stack uses.

The stack talks to one OpenAI-compatible address, `[ai] openai_url`.
Whoever serves it does not matter. It can be the engine the stack
manages here or an AI app on this Mac. It can also be another machine
on the network, or a hosted provider.

`managed` is the engine the stack runs. Through `stack up ai`, it
installs oMLX when it is missing and starts it. When that fails, it
gives up and keeps `[ai]` as it was. Any other target is an address the
stack does not manage, and nothing is installed. Either way the command
checks that the server answers. It picks a model the server has and
writes `[ai]` in stack.toml.

Voice messages go to `[ai] whisper_url` when a speech server is set,
whatever the AI server offers. Without one they go to the AI server.
That server can transcribe only if it lists a speech-to-text model. The
command looks for one and records it as `[ai] whisper_model`. It says
when there is none. `--whisper <url>` sets a speech server, `--whisper
ai` removes it.

Once `[ai]` names a server the stack does not manage, the command asks
it one tiny question. It keeps the answer (`answer.py`), as the AI's
run does. A server that lists its models and fails every completion
gives a warning with its error. The setup page then says that the AI
does not answer. `managed` asks once, through the run it starts.

Nothing restarts. The command names the running stacklets that read the
address, and `stack restart` with those ids applies it. In domain mode
the proxy's routes for `openai.<domain>` and `stt.<domain>` are written
and reloaded at once, without a restart.

The switch is refused while a run of the ai stacklet goes on (`stack ai
prepare`, `stack up ai`), and the refusal names the run. Those runs read
`[ai]` as they began. Without the refusal they would install or
download for a route the admin left. `[ai]` then stays as it was.

`managed --no-start` writes `[ai]` for the engine the stack manages and
starts nothing. The setup page uses it. Then the page starts the AI's
run as any stacklet's tile does. That run prepares oMLX and the models
and holds only the AI's own lock. The rest of the stack starts
meanwhile, because nothing else waits for that lock. Run `stack up ai`
afterwards in the terminal for the same.

`--key -` reads the key from stdin, as `--answers -` does. The reason
is that a command line is visible to every process on the Mac. The
setup page's "Use another AI server" runs the command that way, through
the host API.

An error that the page explains in its own words carries a `reason`.
The reasons are `key`, `unreachable` and `model`. `key` means the
server wants a key, or refused the one given. `unreachable` means
nothing answers. `model` means several models, or not the one asked
for, and `models` lists them.

A model `[ai] default` names stays when the new server lists it, and
the command asks nothing. `--ask-model` asks all the same when the
server lists several, and the answer's `default` names the listed one.
The setup's route form runs it that way, because before a route
`[ai] default` is the installer's pick for this Mac's memory.

    stack ai switch managed
    stack ai switch managed --no-start
    stack ai switch localhost:8888
    stack ai switch 192.168.1.20:11434
    stack ai switch https://api.example.com --key sk-... --model gpt-4.1-mini
    echo sk-... | stack ai switch https://api.example.com --key -
    stack ai switch 192.168.1.20:8000 --whisper 192.168.1.20:42062
"""

HELP = "Choose the AI server: the engine the stack manages, or any other address"

import argparse
import sys
import tomllib
from pathlib import Path

from stack import runs
from stack.profile import speech_is_off
from stack.stack import AI_EXTERNAL, AI_MANAGED

from .. import host_services, omlx_app
from ..local_mode import MANAGED_ENGINE, bring_up, engine_model, managed_engine, replaced
from ..omlx_service import UnreadableSettings
# Any value works for a server without auth, and the OpenAI clients
# refuse an empty key.
from ..omlx import PLACEHOLDER_KEY as _NO_KEY, managed_key

# `--key -`: the key comes on stdin, never on the command line.
_FROM_STDIN = "-"

# The reason of a refusal while the oMLX app runs, as the setup page names it.
OMLX_APP = "omlx_app"
# The target that names the engine the stack manages, the word its route
# has in `[ai] provider`.
MANAGED = AI_MANAGED

# `--whisper ai`: no dedicated speech server, the AI server transcribes.
_VIA_AI = "ai"


def _parse(args: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="stack ai switch", description=HELP)
    p.add_argument("target", help="'managed' for the engine the stack runs on "
                                  "this Mac, or the address of an "
                                  "OpenAI-compatible server")
    p.add_argument("--key", default="", help="API key, if the server needs one; "
                                              "'-' reads it from stdin")
    p.add_argument("--model", default="", help="model id the stack uses by default")
    p.add_argument("--ask-model", action="store_true",
                   help="ask for the model when the server lists several, even when "
                        "it lists [ai] default")
    p.add_argument("--whisper", default="",
                   help="a dedicated speech-to-text server for voice messages, "
                        "or 'ai' to send them to the AI server")
    p.add_argument("--whisper-key", default="",
                   help="API key for the speech-to-text server, if it needs one")
    p.add_argument("--no-start", action="store_true",
                   help="with 'managed': write [ai] and start nothing; "
                        "'stack up ai' installs and starts it")
    return p.parse_args(args)


def _matches(model: str, available: list[str]) -> str | None:
    """The listed id for a model, compared by short name either way.
    Servers list ids with or without the org prefix."""
    short = model.rsplit("/", 1)[-1]
    return next((m for m in available if short in m or m in short), None)


def _choose_model(asked: str, current: str, available: list[str], *,
                  keep_current: bool = True) -> dict:
    """The model to write, or an error with the `models` to choose from.

    An asked model must be listed. Otherwise `current`, `[ai] default`,
    stays when listed, unless `keep_current` is False (`--ask-model`): the
    setup runs it that way, because the installer wrote `current` for this
    Mac's memory and the admin never chose it. Then several models are a
    choice, and the answer's `default` names the listed `current`.

        _choose_model("", "qwen3:8b", ["qwen3:8b", "qwen3:32b"])
        # {"model": "qwen3:8b"}
        _choose_model("", "qwen3:8b", ["qwen3:8b", "qwen3:32b"], keep_current=False)
        # {"error": ..., "reason": "model", "models": [...], "default": "qwen3:8b"}
    """
    if not available:
        # Some providers do not list models. Nothing to check against.
        return {"model": asked or current}
    if asked:
        if found := _matches(asked, available):
            return {"model": found}
        return {"error": f"The server does not list {asked}.",
                "reason": "model", "models": available}
    found = _matches(current, available) if current else None
    if found and keep_current:
        return {"model": found}
    if len(available) == 1:
        return {"model": available[0]}
    return {"error": "The server lists several models. Choose one with "
                     "--model <id>:\n" + "\n".join(f"    {m}" for m in available),
            "reason": "model", "models": available, **({"default": found} if found else {})}


def _speech_models(models: list[str]) -> list[str]:
    """Speech-to-text models in a server's list. A server that answers
    the transcription route without one loaded fails every voice message
    with "model not found", so the route alone proves nothing."""
    return [m for m in models if "whisper" in m.lower() or "transcribe" in m.lower()]


def _speech_server(opts, managed: bool, current: str, *, speech: bool) -> str:
    """The dedicated speech server after this command, "" for none.

    An explicit `--whisper` decides. Otherwise `managed` brings the
    stack's Whisper back with its engine when `speech` is on, and none
    with speech off (`stack.profile.speech_is_off`), because its run
    installs none. Any other switch keeps the speech server the admin
    already chose: keeping voice on this Mac while text goes elsewhere is
    a reasonable choice to have made.
    """
    if opts.whisper == _VIA_AI:
        return ""
    if opts.whisper:
        from ..backend import normalize_url
        return normalize_url(opts.whisper)
    if managed:
        return MANAGED_ENGINE["whisper_url"] if speech else ""
    return current


# The template variables this command changes the value of.
_CHANGED_VARS = ("{ai_openai_", "{ai_whisper_", "{ai_default_model")


def ai_consumers(repo_root: Path) -> set[str]:
    """Stacklets whose environment is rendered from a variable this
    command changes. They pick up the new value only when their env is
    rendered again."""
    ids = set()
    for manifest in repo_root.glob("stacklets/*/stacklet.toml"):
        env = tomllib.loads(manifest.read_text()).get("env", {}).get("defaults", {})
        if any(var in str(v) for v in env.values() for var in _CHANGED_VARS):
            ids.add(manifest.parent.name)
    return ids


def running_stacklets() -> set[str]:
    from stack.docker import project_states
    return {i for i, state in project_states().items()
            if state in ("running", "starting", "failing")}


def _run_the_engine(config: dict, ai: dict, model: str) -> dict | None:
    """Hand `[ai]` to the engine the stack manages and bring it up.

    `stack up ai` installs whatever is missing (the stacklet, or oMLX on
    a Mac that ran only the voice services), downloads the default model
    and starts it, so `model`, the one it downloads when famstack's oMLX
    does not hold it (`engine_model`), is written before it runs. When it
    fails, `[ai]` goes back to what it was, so the stack keeps a server
    that answers. The proxy's routes go back with it, and the LaunchAgents
    the run started are stopped and removed (`host_services`), so none
    runs for a server `[ai]` does not name, now or after the next login.
    When another switch wrote `[ai]` meanwhile, its route stays as it is.
    A refusal names the run that holds the AI's lock. A settings file of famstack's oMLX
    that cannot be read stops it before anything is written. So does an ai
    stacklet that `stack up ai` would refuse (`stack.snapshot.guard`), such
    as one that waits for its snapshot: the error
    says what to run first. Returns an error, or None when the engine is up.
    """
    if refused := _refused_start(config):
        kept = ai.get("openai_url") or "no AI server"
        return {"error": f"The ai stacklet cannot start now, so the stack still uses {kept}. "
                         f"{refused}. Then run the switch again."}
    try:
        engine = managed_engine(config["data_dir"])
    except UnreadableSettings as e:
        return {"error": str(e)}
    settings = {**engine, "default": model}
    before = {k: ai.get(k, "") for k in settings}
    agents_before = host_services.up(host_services.shell)
    config["set_cfgs"]("ai", settings)
    code = bring_up(config)
    if code == 0:
        return None
    kept = before["openai_url"] or "no AI server"
    if _written_ai(config).items() >= settings.items():
        _put_back(config, before, agents_before)
    else:
        # Another switch wrote `[ai]` since: its route stays, with its
        # proxy routes and agents.
        kept = _written_ai(config).get("openai_url") or "no AI server"
    if code == runs.EXIT_ALREADY_RUNNING:
        return {"error": f"{_busy(Path(config['instance_dir']))}, so the stack still uses "
                         f"{kept}. Try again when it is done."}
    return {"error": f"Bringing up the ai stacklet failed, so the stack "
                     f"still uses {kept}. Its output above says why."}


def _refused_start(config: dict) -> str | None:
    """The refusal `stack up ai` would answer now, or None. The switch asks
    first, because a refused start would leave `[ai]` written for an
    engine that does not run, and the run's own answer goes to stderr."""
    from stack.snapshot import guard
    from stack.stack import Stack

    stck = Stack(Path(config["repo_root"]), Path(config["data_dir"]),
                 instance_dir=Path(config["instance_dir"]))
    refused = guard.starting(stck, "ai")
    return refused["error"].rstrip(".") if refused else None


def _put_back(config: dict, before: dict, agents_before: set[str]) -> None:
    """`[ai]` as it was before the switch, the proxy's routes with it, and
    no agent the failed run started."""
    config["set_cfgs"]("ai", before)
    # The run may have written the proxy's routes for the managed engine
    # before it failed; they follow `[ai]` back.
    config["reload_proxy"]()
    # No agent stays for a server `[ai]` no longer names: what the failed
    # run started goes, what ran before (Whisper beside a server
    # elsewhere) stays.
    for label in host_services.up(host_services.shell) - agents_before:
        host_services.stop(host_services.shell, label)


def _busy(instance_dir: Path) -> str:
    """The run that refused `stack up ai`, read from the lock it holds: a
    run of the AI (a preparation, another switch), else the stack's run.
    Through the host API a run does not wait its turn (`stack.runs`), and
    the refusal went to stderr only."""
    if holder := dict(runs.held_elsewhere(instance_dir)).get("ai"):
        return str(runs.AlreadyRunning("ai", holder))
    if holder := runs.running(instance_dir):
        return f"another run goes on: {runs.describe(holder)}"
    return "another run went on"


def _written_ai(config: dict) -> dict:
    """`[ai]` as `stack.toml` holds it now, after the run wrote it."""
    toml = Path(config["instance_dir"]) / "stack.toml"
    return tomllib.loads(toml.read_text()).get("ai", {})


def run(args, stacklet, config):
    """Switch the route, holding the ai stacklet's run lock while `[ai]` is
    read and written (`runs.reserve`): refused, naming the run, while the
    AI is prepared or started, which read `[ai]` as they began. `managed`
    only checks the lock, because its own `stack up ai` takes it next."""
    opts = _parse(args)
    instance_dir = Path(config["instance_dir"])
    try:
        if opts.target == MANAGED and opts.no_start:
            # Handed over already, by another browser whose run now holds
            # the AI's lock: nothing to write, so no lock to wait for.
            if _handed(config):
                return _engine_answer(MANAGED_ENGINE)
            with runs.reserve(instance_dir, ["ai"], action="switch"):
                return _hand_to_the_engine(config)
        if opts.target == MANAGED:
            with runs.reserve(instance_dir, ["ai"], action="switch"):
                pass
            return _switch(opts, config)
        with runs.reserve(instance_dir, ["ai"], action="switch"):
            return _switch(opts, config)
    except runs.AlreadyRunning as busy:
        return {"error": f"{busy}. The route stays as it is; try again when that run is done."}


def _hand_to_the_engine(config: dict) -> dict:
    """`managed --no-start`: `[ai]` for the engine the stack manages, from
    no AI, a server elsewhere or nothing set, and nothing started. The
    model is one famstack's oMLX holds, or the one it downloads
    (`engine_model`); the answer's `notes` say what it replaced. The
    answer names the run that installs and starts it.

        _hand_to_the_engine(config)
        # {"provider": "managed", "openai_url": "http://localhost:42060/v1", "start": "stack up ai"}

    A settings file of famstack's oMLX that cannot be read is an error,
    and nothing is written. So is the oMLX app running (`reason`
    `omlx_app`): two MLX servers on one graphics chip can crash the Mac,
    so famstack's oMLX is not even chosen beside it.
    """
    if omlx_app.running():
        return {"error": omlx_app.QUIT_FIRST, "reason": OMLX_APP}
    stack = config.get("stack", {})
    try:
        engine = managed_engine(config["data_dir"])
        model = engine_model(stack)
    except (UnreadableSettings, ValueError) as e:
        # ValueError: a `[core] profile` that names no profile.
        return {"error": str(e)}
    config["set_cfgs"]("ai", {**engine, "default": model})
    note = replaced(stack, model)
    return {**_engine_answer(engine), **({"notes": [note]} if note else {})}


def _handed(config: dict) -> bool:
    """Whether `[ai]` names the engine the stack manages, at its address and
    with the key its settings file holds (`omlx.managed_key`, read only):
    `managed --no-start` would write nothing. A model famstack's oMLX
    neither holds nor downloads (`engine_model`) is not handed either, so
    the write path replaces it. A file it cannot read, or a `[core]
    profile` that names none, is not handed: the write path says why."""
    ai = config.get("stack", {}).get("ai", {})
    try:
        key = managed_key(config["data_dir"])
        model = engine_model(config.get("stack", {}))
    except (UnreadableSettings, ValueError):
        return False
    return (ai.get("provider") == MANAGED and ai.get("openai_url") == MANAGED_ENGINE["openai_url"]
            and key != "" and ai.get("openai_key") == key
            and ai.get("default") == model)


def _engine_answer(engine: dict) -> dict:
    """The answer of `managed --no-start`: the route, and the run that
    installs and starts it."""
    return {"provider": engine["provider"], "openai_url": engine["openai_url"],
            "start": "stack up ai"}


def _switch(opts, config) -> dict:
    """`run` once the ai stacklet's lock allowed it."""
    from ..answer import check
    from stack.ai.kept_answer import said
    from ..backend import normalize_url, _probe
    from stack.ai.probe import stays_home, transcribes

    ai = config.get("stack", {}).get("ai", {})

    managed = opts.target == MANAGED
    replacing = ""
    if managed:
        try:
            model = engine_model(config.get("stack", {}), opts.model)
        except ValueError as e:
            # A `[core] profile` that names no profile: said, nothing written.
            return {"error": str(e)}
        # A `--model` is the admin's choice and needs no note.
        replacing = "" if opts.model else replaced(config.get("stack", {}), model)
        if failed := _run_the_engine(config, ai, model):
            return failed
    if managed:
        # `[ai]` as the run left it: the run asked the engine with it and
        # kept that answer, which the setup page reads for this `[ai]`.
        # So the address, the key and the model stay as they are.
        ai = _written_ai(config)
    url = ai.get("openai_url", "") if managed else normalize_url(opts.target)
    key = ai.get("openai_key", "") if managed else _key(opts.key)
    speech_on = not speech_is_off({"ai": ai})

    probe = _probe(url, key)
    if probe.needs_auth:
        if key:
            return {"error": f"The server at {url} did not accept this API key.",
                    "reason": "key"}
        return {"error": f"The server at {url} wants an API key. "
                         "Pass it with --key <key>.", "reason": "key"}
    if not probe.reachable:
        if managed:
            return {"error": f"The engine the stack manages is not answering "
                             f"at {url}. './stack logs ai' may say why."}
        return {"error": f"Nothing answers at {url}. Check the address "
                         "and that the server is running.", "reason": "unreachable"}

    speech_models = _speech_models(probe.models)
    chat = [m for m in probe.models if m not in speech_models]
    chosen = ({"model": ai.get("default", "")} if managed
              else _choose_model(opts.model, ai.get("default", ""), chat,
                                 keep_current=not opts.ask_model))
    if "error" in chosen:
        return chosen

    whisper = _speech_server(opts, managed, ai.get("whisper_url", ""), speech=speech_on)
    if not whisper and not speech_models and opts.whisper == _VIA_AI:
        return {"error": f"The AI server at {url} lists no speech-to-text "
                         "model, so it cannot transcribe voice messages.",
                "models": probe.models}

    notes, warnings = [replacing] if replacing else [], []
    speech_model = ""
    if whisper:
        whisper_key = opts.whisper_key or ai.get("whisper_key") or _NO_KEY
        if not transcribes(whisper, whisper_key):
            warnings.append(
                f"The speech server at {whisper} does not answer the "
                "transcription call, so voice messages will fail.")
        if speech_models:
            notes.append(
                f"The AI server also lists {speech_models[0]}. "
                "'--whisper ai' sends voice messages there instead.")
    elif speech_models and speech_on:
        # With speech off no voice messages are transcribed, so a speech
        # model the server lists is neither set nor named.
        current = ai.get("whisper_model", "")
        speech_model = current if current in speech_models else speech_models[0]
    elif speech_on:
        # With speech off there are no voice messages to fail.
        warnings.append(
            f"The AI server at {url} lists no speech-to-text model, so "
            "voice messages will fail. Pass --whisper <url> for a "
            "speech server.")

    # The route in one rewrite: a write stopped halfway never leaves one
    # server's address with another server's key.
    route = {"provider": AI_MANAGED if managed else AI_EXTERNAL,
             "openai_url": url, "openai_key": key or _NO_KEY}
    if chosen["model"]:
        route["default"] = chosen["model"]
    route["whisper_url"] = whisper
    if opts.whisper_key or not whisper:
        route["whisper_key"] = opts.whisper_key
    if speech_model:
        route["whisper_model"] = speech_model
    config["set_cfgs"]("ai", route)

    # The server listed its models; whether it answers is one question more,
    # asked with what was just written and kept for the setup page. The
    # engine the stack manages was asked by its run (`stack up ai`).
    asked = None if managed else check(
        config["instance_dir"], {"openai_url": url, "openai_key": key or _NO_KEY,
                                 "default": chosen["model"] or ai.get("default", "")})
    if asked and not asked["ok"]:
        warnings.append(said(asked))

    # In domain mode `openai.<domain>` and `stt.<domain>` go through the
    # proxy to the address in `[ai]`, so its routes follow now; the
    # stacklets that read the address follow on their restart. After the
    # server was asked, so a proxy that does not answer costs no answer;
    # it is a warning, never an error.
    config["reload_proxy"]()

    voice_url = whisper or url
    leaving = sorted({u for u in (url, voice_url) if not stays_home(u)})
    if leaving:
        warnings.append(
            f"{' and '.join(leaving)} is outside your home network. Document "
            "text, notes, chat questions and voice messages are sent there "
            "and processed by whoever runs that server.")

    running = running_stacklets()
    if not managed and "ai" in running and ai.get("provider") == AI_MANAGED:
        notes.append("The engine the stack manages is still running and no "
                     "longer used. './stack down ai' stops it and frees its "
                     "memory.")

    result = {
        "openai_url": url,
        "model": chosen["model"],
        "whisper_url": voice_url,
        "whisper_model": speech_model,
        "restart": sorted(ai_consumers(Path(config["repo_root"])) & running),
    }
    if asked:
        result["answer"] = asked
    if warnings:
        result["warnings"] = warnings
    if notes:
        result["notes"] = notes

    # Also without a terminal: over ssh or from a script the admin would
    # otherwise see nothing. Under --json this goes to stderr.
    _report(result, dedicated=bool(whisper))
    return result


def _key(given: str) -> str:
    """The API key: `given`, or stdin's first line for `--key -`.

        _key("sk-123")    # "sk-123"
        _key("-")         # what the host API sent on stdin, "" for nothing
    """
    if given != _FROM_STDIN:
        return given
    return sys.stdin.readline().strip()


def _report(result: dict, *, dedicated: bool) -> None:
    from stack.prompt import nl, done, out, warn, dim, TEAL, RESET
    nl()
    done(f"AI server: {result['openai_url']}")
    done(f"Model: {result['model'] or '(unchanged)'}")
    if dedicated:
        out(f"   Voice messages: {result['whisper_url']} (speech server)")
    elif result["whisper_model"]:
        out(f"   Voice messages: the AI server, {result['whisper_model']}")
    for n in result.get("notes", []):
        dim(f"   {n}")
    for w in result.get("warnings", []):
        nl()
        warn(w)
    nl()
    if result["restart"]:
        out("Apply it to what is running:")
        out(f"  {TEAL}./stack restart {' '.join(result['restart'])}{RESET}")
    else:
        dim("Nothing that uses AI is running. It applies on the next 'stack up'.")
    nl()
