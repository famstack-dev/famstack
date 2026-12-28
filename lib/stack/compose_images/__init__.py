"""Pull and build a stacklet's images, for `stack up` and before a restart stops anything.

`stack up` pulls the images that a stacklet's compose file names and that
are missing here. It builds the images of a stacklet with `build = true`.
Both happen just before its containers start.

A restart prepares the images of all its stacklets before it stops any
of them. A build fails when a registry is down, for example. The old
containers must then keep running. The starts of that restart skip both
steps:

    from stack import compose_images

    failed = compose_images.pull_and_build(stck, compose_file, env, build=True)   # None
    compose_images.ready_or_exit(stck, cli, held=["docs"], ids=["docs"])          # or exit 1

A failed build of one stacklet stops the whole restart, because its
stacklets stop together and start together.
"""

from __future__ import annotations

import sys
from pathlib import Path

from .. import docker, env_file, render, run_log
from ..prompt import RED, RESET

__all__ = ["compose_env", "prepare", "pull_and_build", "ready_or_exit"]

NOT_STOPPED = "Nothing was stopped, because an image did not build"
KEEP_RUNNING = "The old containers keep running. See the Docker build output above."


def compose_env(stck, env: dict) -> dict:
    """The environment of a `docker compose` command for a stacklet whose
    rendered env is `env`: that env and the paths compose files name.

        compose_env(stck, render.env(stck, "docs"))["STACK_DATA_DIR"]   # "/Users/homer/famstack-data"
    """
    return {**env, "STACK_DATA_DIR": str(stck.data),
            "STACK_DOMAIN": stck._cfg("core", "domain")}


def pull_and_build(stck, compose_file: Path, env: dict, build: bool) -> dict | None:
    """Pull the missing images of `compose_file`, then build its images
    when `build` is set. None when both went through, or the error result
    of a failed build. A pull that fails is not an error here, because
    `compose up` names the image it cannot find.

    The pull runs on every start, because a release that moves a service
    to a new tag leaves that image missing. `compose up` would download
    it with its output captured, a silent wait behind the start spinner.
    """
    rendered = env_file.located(stck.instance_dir, compose_file.parent)
    with stck.output.spinner("Pulling images"):
        docker.compose_pull(compose_file, rendered, env=env)
    if not build:
        return None
    with stck.output.spinner("Building service") as sp:
        code = docker.compose_build(compose_file, rendered, env=env)
        if code == 0:
            return None
        sp.fail("Build failed")
    return {"error": f"Failed to build services (exit {code})",
            "hint": "See the Docker build output above. Containers were not recreated."}


def prepare(stck, ids: list[str]) -> dict:
    """Pull and build the images of each stacklet in `ids` that has a
    compose file, in that order. Stops at the first failed build.

        prepare(stck, ["docs", "photos"])
        # {"ok": True, "prepared": ["docs", "photos"], "errors": []}
    """
    prepared: list[str] = []
    for sid in ids:
        stacklet = stck._find_stacklet(sid)
        compose_file = stacklet and docker.find_compose_file(Path(stacklet["path"]))
        if not compose_file:
            continue
        build = bool(stacklet.get("manifest", {}).get("build"))
        failed = pull_and_build(stck, compose_file, compose_env(stck, render.env(stck, sid)), build)
        if failed:
            return {"ok": False, "prepared": prepared,
                    "errors": [{"stacklet": sid, "result": failed}]}
        prepared.append(sid)
    return {"ok": True, "prepared": prepared, "errors": []}


def ready_or_exit(stck, cli, held: list[str], ids: list[str]) -> None:
    """Prepare the images of `ids` before a restart stops them
    (`cli.prepare_images`), and return when every build went through.
    Else record the failure as the result of each run of `held`, print
    it and exit 1. Nothing has stopped at that point.

        ready_or_exit(stck, cli, ["docs"], ["docs"])
        #   ✗  Nothing was stopped, because an image did not build
        #
        #       docs: Failed to build services (exit 1)
        #       The old containers keep running. See the Docker build output above.
    """
    result = cli.prepare_images(ids)
    if result["ok"]:
        return
    problems = [f"{e['stacklet']}: {e['result']['error']}" for e in result["errors"]]
    for sid in held:
        run_log.record_result(stck.instance_dir, sid,
                              {"error": NOT_STOPPED, "problems": problems, "stacklet": sid})
    # The layout of `stack.cli.print_error`: the error, a blank line, then
    # one indented line per problem.
    print(f"\n  {RED}✗{RESET}  {NOT_STOPPED}\n", file=sys.stderr)
    for line in [*problems, KEEP_RUNNING]:
        print(f"      {line}", file=sys.stderr)
    sys.exit(1)
