"""stack memory prompt [--lang=de]: show the vocabulary the models are fed.

Prints every vocabulary block that a model receives from the vault, read fresh.
Each has a heading that names the prompts that use it.
The topics and the document types come from `ontology.toml`.
The family members come from their person files, and the correspondents from their cards.
Use it to review what the archivist and the diary see, for example whether the model gets the synonyms.
Use it also to preview what a change to the ontology or to a person file does.

The language is the household's (`[core] language`) unless `--lang`
names another. Nothing is written.

Example:

    stack memory prompt
    stack memory prompt --lang=de
"""

from __future__ import annotations

from pathlib import Path

from ..lib import (
    correspondents_prompt_section,
    get_ontology,
    load_correspondents_from_vault,
    load_persons_from_vault,
    people_prompt_section,
    persons_prompt_section,
    vault_path_for,
)
from ._graph.shared_bucket import shared_bucket
from stack.people import load_people

HELP = "Show the vocabulary the models are fed: topics, family, correspondents"


def _core(config) -> dict:
    return ((config or {}).get("stack") or {}).get("core") or {}


def _language(args, config) -> str:
    for a in args:
        if a.startswith("--lang="):
            return a.split("=", 1)[1]
    return _core(config).get("language") or "en"


def _vault_path(config):
    data_dir = config.get("data_dir") if config else None
    return vault_path_for(Path(data_dir)) if data_dir else None


def _block(heading: str, used_by: str, body: str, empty: str) -> str:
    return f"## {heading}\nUsed by: {used_by}\n\n{body.strip() or empty}\n"


def run(args, stacklet, config):
    lang = _language(args or [], config)
    vault = _vault_path(config)
    bucket = shared_bucket(config)

    ontology = get_ontology(vault).classifier_prompt_section(lang)
    # A file that the readers skip is listed under the block, because an
    # admin looks here when a name is not recognised.
    problems: list[str] = []
    people = load_people(vault, bucket, report=problems.append)
    if people is not None:
        persons = people_prompt_section(people)
        persons_used_by = "document classifier, captures, diary cards and transcription"
    else:
        persons = persons_prompt_section(load_persons_from_vault(vault, bucket) if vault else [])
        persons_used_by = "document classifier"
    if problems:
        persons += "\n\nSkipped, fix these files:\n" + "\n".join(f"  - {p}" for p in problems)
    correspondents = correspondents_prompt_section(
        load_correspondents_from_vault(vault, bucket) if vault else [])

    print("\n".join([
        _block("Topics and document types",
               "document classifier, search query rewrite, diary cards",
               ontology, "(the ontology is empty)"),
        _block("Family members", persons_used_by,
               persons, "(no person files yet)"),
        _block("Correspondents", "document classifier",
               correspondents, "(no correspondent cards yet)"),
    ]))
    return {"ok": True, "lang": lang, "length": len(ontology)}
