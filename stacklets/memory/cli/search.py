"""stack memory search: full-text query over the family memory.

    stack memory search <query> [--nl] [--person <name>] [--tag <value>]
                        [--scope <prefix>] [--audience <people>] [--limit N]
                        [--paths | --count] [--vault <path>]

The command reads the cards in the vault, `<data_dir>/memory/vault/`.
The curator keeps that copy current (ADR-019), therefore a search asks no service and pulls nothing.
It answers in the same way while the curator or Forgejo is down.
The search itself is `memory.lib.search_memory`, which the archivist bot also calls.
Paperless's own search covers the text of the source documents.

Exit codes:

    0  results found
    1  no results
    2  invalid arguments
    3  backend failure: a bad regex, or a vault that cannot be read

The query is a Python regex, case-insensitive, matched against the text of the cards.
`--person` and `--tag` are repeatable.
Values of one option are alternatives, and a card must match each option that is given.
`--tag` ignores spaces: `Person:Homer` matches `Person: Homer`.

`--audience marge` (or `bart,homer`) names who will see the answer.
Only cards that they may all read are searched (`stack.cards.audience`).
An empty value searches only the shared cards.
Without it, the search reads every card, as the admin does on the Mac.
The agent always reads with one, because the host API adds the people in its room.

`--nl` takes a question instead of a regex.
A model answers with 2 to 4 words that a matching card would contain, and those words become the regex.
The command prints them, because a bad rewrite must be visible:

    Searched for: Travel, Shopping, Trip

`--paths` and `--count` leave that line out, because programs read their output.

- A rewrite never makes a search fail. Without a model, the query is searched as it is.
- A single word skips the model, because it is a keyword already.
- The option is explicit, because `?` is a quantifier in a regex. In the chat, a trailing `?` starts the
  same rewrite (`docs/bot/recall.py`).

The model runs in `stack-core-bot-runner` (`cli/_common.py`), because the host uses only the standard library.

Results are sorted by their `date`, newest first. Cards without a date come last.
The default output is one block for each result:

    YYYY-MM-DD [Persons] <relative-path>
      <Title>
      …<one-line excerpt around the match>…
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ..lib import (
    get_ontology,
    keywords_to_regex,
    search_memory,
    split_alternatives,
    vault_path_for,
)

from ._common import dispatch_capture
from ._graph import scopes_for, take_audience
from ._graph.shared_bucket import shared_bucket

# The `/go` namespace owns its own URL shapes; we join, never build.
from stack.links import go_card, public


HELP = "Full-text search over the curated memory vault"


# ── argparse surface ────────────────────────────────────────────────────

def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="stack memory search",
        description=HELP,
    )
    p.add_argument("query", help="search term (regex, case-insensitive)")
    p.add_argument(
        "--nl", action="store_true",
        help=(
            "treat the query as a question: ask the model for search "
            "keywords first, then search for those (falls back to a "
            "literal search when no model is reachable)"
        ),
    )
    p.add_argument(
        "--person", action="append", default=[], metavar="NAME",
        help="filter by person; repeatable, OR within axis",
    )
    p.add_argument(
        "--tag", action="append", default=[], metavar="VALUE",
        help=(
            "filter by tag; repeatable, OR within axis. Whitespace is "
            "normalized so 'Person:Homer' matches 'Person: Homer'."
        ),
    )
    p.add_argument(
        "--scope", action="append", default=[], metavar="PREFIX",
        help=(
            "restrict to vault path prefixes (e.g. family/, marge/); "
            "repeatable, OR within axis. Trailing slash optional."
        ),
    )
    p.add_argument(
        "--limit", type=int, default=20,
        help="maximum results to return (default 20)",
    )
    out = p.add_mutually_exclusive_group()
    out.add_argument(
        "--paths", action="store_true",
        help="print just file paths, newline-delimited",
    )
    out.add_argument(
        "--count", action="store_true",
        help="print just the result count",
    )
    p.add_argument(
        "--vault", default=None, metavar="PATH",
        help="vault path override (defaults to <data_dir>/memory/vault/)",
    )
    p.add_argument(
        "--no-refresh", action="store_true",
        help="changes nothing: a search always reads the vault as it is",
    )
    return p


# ── the sentence path ───────────────────────────────────────────────────

def _resolve_query(query: str) -> tuple[str, list[str]]:
    """Turn a `--nl` question into `(regex, keywords)`.

    Every failure lands on the same answer: `(query, [])`, meaning
    "search what the caller typed". An empty keyword list is how the
    caller tells the difference, and it is also what suppresses the
    `Searched for:` line, because there is nothing to disclose when no
    rewrite happened.

    The single-word short-circuit is a cost decision, not a
    correctness one. `search camping --nl` would round-trip to a
    container and wait on a model to be told that the keyword for
    "camping" is "camping". A query with no whitespace is already the
    shape the walker wants.
    """
    if not _looks_like_a_sentence(query):
        return query, []

    rc, out, reason = dispatch_capture("rewrite", query)
    if rc != 0:
        # Container down, no docker, no AI endpoint, model timed out,
        # or an entry point too old to know the command. Deliberately
        # one branch and one line: the caller asked for results, not
        # for a report on our infrastructure, and a literal search
        # still finds whatever literally matches.
        detail = f" ({reason})" if reason else ""
        print(
            f"[memory] no rewrite available{detail}, "
            "searching the query literally",
            file=sys.stderr,
        )
        return query, []

    keywords = [line.strip() for line in out.splitlines() if line.strip()]
    if not keywords:
        return query, []
    return keywords_to_regex(keywords), keywords


def _looks_like_a_sentence(query: str) -> bool:
    """Is this worth spending a model call on?

    Whitespace is the whole test. One word is a keyword and already
    works; two or more are a phrase, which as a regex means "these
    words, adjacent" and is the case that returns nothing today.
    """
    return len(query.split()) > 1


# ── output ──────────────────────────────────────────────────────────────

def _format_block(r: dict, link_base: str = "", show_matches: bool = False) -> str:
    """Render one result as the default human/agent block.

    `date` is shown as a 10-char placeholder when missing so the
    columns stay aligned; an empty string would shift the persons
    bracket leftwards.

    The last line is the source link, so whoever reads the answer
    this hit ends up in can open the page it came from. It is keyed
    on the capture id, never on `rel`: the path carries the bucket,
    the topic slug and the title slug, and a re-scope, a rename or a
    corrected title moves it. A page with no capture id (a
    hand-written page) gets no line rather than a link that
    would break quietly.

    `show_matches` adds which of several keywords the page contains,
    rarest first. A page that matched only a person's name is rarely
    the answer, and the reader should see that without opening it.
    """
    persons = (
        "[" + ",".join(r["persons"]) + "]" if r["persons"] else "[]"
    )
    date = r["date"] or "----------"
    lines = [
        f"{date} {persons} {r['rel']}",
        f"  {r['title']}",
    ]
    if r["excerpt"]:
        lines.append(f"  …{r['excerpt']}…")
    if show_matches and r.get("matched_terms"):
        lines.append(f"  matches: {', '.join(r['matched_terms'])}")
    if url := public(go_card(r), link_base):
        lines.append(f"  {url}")
    return "\n".join(lines)


def card_link(fields, config) -> str:
    """The public link of the card with this frontmatter. "" without a home
    address, or for a card without an id."""
    return public(go_card(fields), _link_base(config))


def _link_base(config) -> str:
    """The base of a public link. `home_url` is core's mode-correct base, and
    LINK_BASE_URL is that plus `/go`. The containers get it rendered. The host
    joins it the same way, because it reads no container's env."""
    home_url = (config or {}).get("home_url", "")
    return f"{home_url}/go" if home_url else ""


def resolve_vault(vault_arg: str | None, config) -> "Path | dict":
    """The vault to search: `--vault`, else the instance's own.

    It returns an `{"error": ...}` dict when neither is known.
    `stack memory ask` reads the same vault.
    """
    if vault_arg:
        return Path(vault_arg).expanduser().resolve()
    if data_dir := (config or {}).get("data_dir"):
        return vault_path_for(Path(data_dir))
    return {"error": "no vault available: pass --vault or run inside a configured stack"}


# ── entry point ─────────────────────────────────────────────────────────

def run(args, stacklet, config) -> dict | None:
    """Dispatcher entry — `args` is the residual list after the top-level parse.

    argparse handles usage errors itself: on bad input it prints to
    stderr and calls `sys.exit(2)`, which matches our exit-code
    contract. The function returns None on success; "no results"
    exits 1 silently rather than printing an error.
    """
    # `--audience` is read as `find`, `card` and `links` read it: an empty
    # value is nobody, which searches only the shared pages.
    args, audience = take_audience(args)
    parser = _parser()
    ns = parser.parse_args(args)

    vault = resolve_vault(ns.vault, config)
    if isinstance(vault, dict):
        return vault

    if not vault.exists():
        print(f"error: vault not found at {vault}", file=sys.stderr)
        sys.exit(3)

    query, keywords = _resolve_query(ns.query) if ns.nl else (ns.query, [])

    results = search_memory(
        query, vault,
        persons=ns.person, tags=ns.tag,
        scopes=_scopes(ns.scope or None, scopes_for(audience, config)),
        limit=ns.limit,
        # The instance's shared bucket titles a topic id two buckets share.
        ontology=get_ontology(vault, shared_bucket(config)),
    )

    # Before the results, and before the no-results exit: a rewrite
    # that found nothing is exactly when a family needs to see which
    # words were used. Machine-readable modes stay machine-readable.
    if keywords and not (ns.paths or ns.count):
        print(f"Searched for: {', '.join(keywords)}\n")

    if not results:
        sys.exit(1)

    if ns.count:
        print(len(results))
        return None

    if ns.paths:
        for r in results:
            print(r["rel"])
        return None

    link_base = _link_base(config)
    show_matches = len(split_alternatives(query)) > 1
    print("\n\n".join(_format_block(r, link_base, show_matches) for r in results))
    return None


def _scopes(asked: list[str] | None, readable: list[str] | None) -> list[str] | None:
    """The folders searched: those `--scope` asked for, within those the audience
    may read. None searches everything; an empty list searches nothing.

        _scopes(["marge/notes"], ["bart/", "family/"])   []
        _scopes(None, ["family/"])                       ["family/"]
    """
    if readable is None or asked is None:
        return readable if asked is None else asked
    # SAFETY: a scope the caller names never widens what the audience may read.
    return [scope for scope in asked
            if any(f"{scope.rstrip('/')}/".startswith(folder) for folder in readable)]
