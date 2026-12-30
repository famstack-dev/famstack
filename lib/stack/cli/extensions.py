"""`./stack extensions`: the catalog, installing from a git repo, and updating.

    ./stack extensions list                  # the catalog and what is installed
    ./stack extensions add hue               # one from the catalog
    ./stack extensions add <git-url> [<id>]  # one from any repo, after a warning
    ./stack extensions update [<id>...]      # the installed ones, from their repo

Fetching, checking and copying are in `stack.extensions`, and so is the
update (`stack.extensions.update_cli`). This module asks, warns and refuses.
The decisions are in ADR-022.
"""

from __future__ import annotations

import sys
from pathlib import Path

from .. import docker, runs
from ..extensions import (
    CATALOG_CACHE, NEEDS_YES, CopyFailed, FetchFailed, catalog_url, fetch, foreign_consent, install,
    is_url, leftover_incoming, load_catalog, read_source, recordable_source, same_repo,
    save_catalog, short_url,
)
from ..manifests import mounted_extension_dir
from ..prompt import BOLD, DIM, GREEN, ORANGE, RESET, TEAL, ask, short_path
from .common import refuse


def handle_extensions(stck, args):
    """`stack extensions list|add|update`: the catalog, installing from a
    repo, and updating from it.

    `add` copies one stacklet out of a git repo into the first extension
    dir and starts nothing. `stack up <id>` does that, as for any other.
    `update` replaces installed ones with the newest version of their repo
    and starts or stops nothing.
    """
    if args.extensions_action == "list":
        _extensions_list(stck)
    elif args.extensions_action == "add":
        _extensions_add(stck, args)
    elif args.extensions_action == "update":
        from ..extensions.update_cli import run_update
        run_update(stck, args)
    else:
        print(f"\n  {BOLD}stack extensions{RESET}\n")
        print(f"    {TEAL}{'list':<25}{RESET}What the catalog offers and what is installed")
        print(f"    {TEAL}{'add <id>':<25}{RESET}Install an extension from the catalog")
        print(f"    {TEAL}{'add <git-url> [<id>]':<25}{RESET}Install one from any git repo")
        print(f"    {TEAL}{'update [<id>...]':<25}{RESET}Update installed extensions from their repo\n")


def _extensions_list(stck) -> None:
    """The catalog's extensions, then what is installed from elsewhere or by hand.

    An installed extension is matched to the catalog by its `.source.toml`,
    and is out of date when the tree of its path there has moved on. What
    is installed is listed even when the catalog cannot be reached: it is
    on this Mac.
    """
    url = catalog_url(stck.config)
    catalog, failure = _read_catalog(stck, url)
    installed = [(s, read_source(Path(s["path"])))
                 for s in stck.discover() if s.get("source") == "extension"]
    ours = {src.path: (s, src) for s, src in installed if src and same_repo(src.url, url)}

    def row(sid, name, stage, detail=""):
        print(f"    {sid:<12} {name:<28} {DIM}{stage:<12}{RESET}{detail}".rstrip())

    print(f"\n  {BOLD}Catalog{RESET}  {DIM}{short_url(url)}{RESET}")
    if failure:
        print(f"  {ORANGE}\u26a0{RESET}  Could not reach the catalog: {failure}")
        if catalog:
            print(f"     {DIM}As fetched on {catalog['fetched']}:{RESET}")
    outdated = []
    for entry in (catalog or {}).get("extensions", []):
        detail = ""
        if mine := ours.pop(entry["path"], None):
            detail = "installed"
            if mine[1].tree != entry["tree"]:
                detail = f"{ORANGE}installed, update available{RESET}"
                outdated.append(mine[0]["id"])
        row(entry["id"], entry["name"], entry["stage"], detail)
    for s, _ in ours.values():
        row(s["id"], s["name"], s["stage"], "installed")

    elsewhere = [(s, src) for s, src in installed if src and not same_repo(src.url, url)]
    if elsewhere:
        print(f"\n  {BOLD}Installed from elsewhere{RESET}")
        for s, src in elsewhere:
            row(s["id"], s["name"], s["stage"], f"{short_url(src.url)} @ {src.commit[:7]}")
    by_hand = [s for s, src in installed if not src]
    if by_hand:
        print(f"\n  {BOLD}Installed by hand{RESET}")
        for s in by_hand:
            row(s["id"], s["name"], s["stage"], short_path(s["path"]))
    print()
    for s, _ in installed:
        if not runs.is_held(stck.instance_dir, s["id"]) and (leftovers := leftover_incoming(Path(s["path"]))):
            where = ", ".join(short_path(p) for p in leftovers)
            print(f"  {ORANGE}\u26a0{RESET}  {s['id']}: leftover files from an earlier update in {where}")
            print("     Move any files you want to keep back, then remove that folder.")
    if outdated:
        print(f"  {DIM}Update:{RESET}   stack extensions update {' '.join(outdated)}")
    print(f"  {DIM}Install:{RESET}  stack extensions add <id | git-url>\n")


def _read_catalog(stck, url: str) -> tuple[dict | None, str | None]:
    """The catalog fetched now, or as last fetched; and why it could not
    be fetched, if it could not. Kept in the instance's `.stack/`, so
    listing never creates an extension dir."""
    cache = stck.instance_dir / ".stack" / CATALOG_CACHE
    print("  Fetching the catalog...", file=sys.stderr)
    failure = None
    try:
        with fetch(url) as repo:
            save_catalog(cache, repo)
    except FetchFailed as e:
        failure = str(e)
    return load_catalog(cache, url), failure


def _extensions_add(stck, args) -> None:
    """Install one extension, from the catalog by id or from any git URL."""
    catalog = catalog_url(stck.config)
    if is_url(args.source):
        url, wanted = recordable_source(args.source), args.id
    elif args.id:
        refuse("Name one extension: stack extensions add <id>, "
               "or stack extensions add <git-url> <id>")
    else:
        url, wanted = catalog, args.source

    print(f"  Fetching {url}...", file=sys.stderr)
    try:
        with fetch(url) as repo:
            installed = _install_from(stck, repo, wanted, same_repo(url, catalog), args.yes)
    except FetchFailed as e:
        refuse(f"Could not fetch {url}", problems=[str(e)])
    if installed:
        offer, target = installed
        print(f"\n  {GREEN}✓{RESET}  {offer.name} installed in {short_path(target)}")
        # The extension knows its next step: hue pairs with a bridge and has
        # nothing to start. `stack up` is named when it runs something, or
        # when there is no README to say what comes next.
        readme = target / "README.md"
        if readme.is_file():
            print(f"  Next: read {short_path(readme)}")
        if _runs_on_up(target) or not readme.is_file():
            print(f"  Start it with: {TEAL}stack up {offer.id}{RESET}")
        print()


def _runs_on_up(folder: Path) -> bool:
    """Whether `stack up` runs anything of this stacklet: containers, or
    a lifecycle hook (`hooks/on_*`)."""
    hooks = folder / "hooks"
    return (docker.find_compose_file(folder) is not None
            or (hooks.is_dir() and any(hooks.glob("on_*"))))


def _install_from(stck, repo, wanted, trusted, yes):
    """Pick, check, warn and copy. The offer and its folder, or None when
    the admin said no; a refusal exits. `trusted` is the catalog: its
    extensions were reviewed, so they install without the warning."""
    offer = _pick_offer(repo, wanted, trusted)
    if offer is None:
        return None
    if problems := offer.problems():
        refuse(f"{offer.id or repo.url} cannot be installed", problems=problems)
    _refuse_if_taken(stck, offer.id)

    consent = trusted or foreign_consent(stck, repo, offer, f"Install {offer.id}?", yes)
    if consent is None:
        refuse(NEEDS_YES)
    if not consent:
        print(f"  {DIM}Nothing installed{RESET}\n")
        return None
    try:
        return offer, install(repo, offer, mounted_extension_dir(stck))
    except CopyFailed as e:
        refuse(f"Could not copy {offer.id} into {mounted_extension_dir(stck)}", problems=[str(e)])


def _pick_offer(repo, wanted, trusted):
    """The stacklet to install: the one named, the only one, or the one
    the admin picks. Never all of them: each is code to trust on its own."""
    offers = repo.offers
    if not offers:
        refuse(f"No stacklet in {repo.url}",
               problems=["Looked for stacklet.toml at its root, then in each folder one level down."])
    if wanted:
        if offer := repo.offer(wanted):
            return offer
        refuse(f"{'The catalog' if trusted else repo.url} has no extension {wanted}",
               problems=[f"It has: {', '.join(o.id for o in offers)}"])
    if len(offers) == 1:
        return offers[0]
    if not sys.stdin.isatty():
        refuse(f"{repo.url} holds {len(offers)} extensions. Name the one to install:",
               problems=[f"stack extensions add {repo.url} {o.id}" for o in offers])

    print(f"\n  {repo.url} holds {len(offers)} extensions:\n")
    for number, o in enumerate(offers, 1):
        print(f"    {number}  {o.id:<12} {o.name}")
    print()
    count = len(offers)
    answer = ask(f"Which one? [1-{count}]", validate=lambda v: None if (
        v.isdigit() and 1 <= int(v) <= count) else f"A number from 1 to {count}")
    return offers[int(answer) - 1] if answer else None


def _refuse_if_taken(stck, sid: str) -> None:
    """Refuse an id something else already has: the release, an installed
    extension in any extension dir, or a folder of that name."""
    for s in stck.discover():
        if s["id"] != sid:
            continue
        if s.get("source") == "repo":
            refuse(f"{sid} ships with {stck.product_name()}",
                   problems=["The release wins a clash of ids, so this one would never load."])
        refuse(f"{sid} is already installed in {s['path']}")
    if (target := mounted_extension_dir(stck) / sid).exists():
        refuse(f"{target} already exists")

