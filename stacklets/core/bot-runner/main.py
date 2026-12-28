"""Bot runner — discovers and runs bots from across all enabled stacklets.

Convention-based discovery:
  1. Scans /stacklets/*/bot/bot.toml (and /extensions/*, for stacklets
     that live outside the repo) for enabled stacklets
  2. Waits for Matrix to be available
  3. Creates Matrix accounts and rooms
  4. Waits until no enabled stacklet has a migration left to run
  5. Launches all bots concurrently in one async process

A stacklet ships a bot by adding a bot/ directory with bot.toml and
a Python file. The runner discovers it automatically on next restart.

Bot ID convention: always ends with -bot (e.g. archivist-bot).
Module convention: strip -bot suffix -> archivist.py -> ArchivistBot.
A declaration's `module` names another file, or another stacklet's
(`"<stacklet>/<stem>"`), whose code then answers as the declared account.
"""

import asyncio
import json
import os
import signal
import sys
from pathlib import Path

from loguru import logger

from stack.bot_declarations import bot_dir, declaration_files, password_name, read
from stack.migrations import Migrations, until_migrated
from stack.stacklet_code import import_stacklets, load


# ── Logging ──────────────────────────────────────────────────────────────
logger.remove()
logger.add(
    sys.stderr,
    format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level:<7}</level> | {message}",
    level=os.environ.get("LOG_LEVEL", "INFO"),
)

# ── Config from environment ──────────────────────────────────────────────
MATRIX_HOMESERVER = os.environ.get("MATRIX_HOMESERVER", "http://stack-messages-synapse:8008")
MATRIX_SERVER_NAME = os.environ.get("MATRIX_SERVER_NAME", "")
DATA_DIR = Path("/data")
STACKLETS_DIR = Path("/stacklets")
# Stacklets that do not ship with the repo are mounted from the framework's
# extensions dir. Both trees have the same shape, so the runner searches
# them in the order the CLI discovers them: repo first, extensions second.
EXTENSIONS_DIR = Path("/extensions")
STACKLET_ROOTS = (STACKLETS_DIR, EXTENSIONS_DIR)
# How often held bots look again at the migrations they wait for: the
# longest a message waits once the last migration has run.
MIGRATIONS_POLL_SECS = 5


def _old_env(name):
    """The exit of the runner when core's env has no usable value for `name`.

    An env of an older release lacks it, after an update whose restart has
    not run. A runner that went on would find no bots and look healthy.
    """
    logger.error("Core's settings are from an older release: {} is missing or not "
                 "readable. Run on the Mac: ./stack restart", name)
    return SystemExit(1)


def _enabled_stacklets():
    """The ids of the stacklets that are set up, as core's env lists them.
    Core is always among them, so an empty list ends the runner."""
    enabled = {sid for sid in os.environ.get("ENABLED_STACKLETS", "").split(",") if sid}
    if not enabled:
        raise _old_env("ENABLED_STACKLETS")
    return enabled


def _bot_passwords():
    """The bots' passwords from core's env, by the name each has in the
    secrets store (`stack.bot_declarations`). The store is not mounted."""
    try:
        passwords = json.loads(os.environ.get("BOT_PASSWORDS_JSON", ""))
    except ValueError:
        passwords = None
    if not isinstance(passwords, dict):
        raise _old_env("BOT_PASSWORDS_JSON")
    return passwords


def discover_bots():
    """Scan enabled stacklets for bot/bot.toml declarations.

    Returns a list of bot configs ready for instantiation.

    The stacklets in `STACKLET_ROOTS` are registered first, in the order
    they are searched: a bot is a module of its stacklet's package and may
    import another stacklet's by its package name (`stacklets.memory.lib`).
    """
    import_stacklets(STACKLET_ROOTS)
    enabled = _enabled_stacklets()
    logger.info("Enabled stacklets: {}", ", ".join(sorted(enabled)))

    passwords = _bot_passwords()

    bots = []

    for stacklet_id in sorted(enabled):
        own_dir = bot_dir(stacklet_id, STACKLET_ROOTS)
        for bot_toml in declaration_files(own_dir):
            logger.info("Found bot declaration: {}", bot_toml)

            try:
                decl = read(bot_toml, os.environ)
            except Exception as e:
                logger.warning("Failed to parse {}: {}", bot_toml, e)
                continue

            bot_id = decl.get("id", "")
            if not bot_id:
                logger.warning("Bot in {} has no 'id' field, skipping", bot_toml)
                continue

            if not MATRIX_SERVER_NAME:
                logger.error("MATRIX_SERVER_NAME not set — run 'stack up messages' first")
                continue

            secret_key = password_name(stacklet_id, decl)
            password = passwords.get(secret_key, "")

            if not password:
                logger.warning("Bot {} has no password (expected {} in the secrets store), skipping",
                               bot_id, secret_key)
                continue

            # Session dir: per-stacklet under data. Multiple bots in one
            # stacklet share it safely — MicroBot namespaces its files by
            # bot name (stacker-bot.session.json vs mail-bot.session.json).
            session_dir = DATA_DIR / stacklet_id / "bot"
            session_dir.mkdir(parents=True, exist_ok=True)
            logger.debug("Bot {} session dir: {}", bot_id, session_dir)

            module = bot_module(decl, stacklet_id)
            if module is None:
                module_dir, module_stem, class_name = own_dir, None, None
                logger.info("Bot {}: account only, no module answers as it here", bot_id)
            else:
                code_stacklet, module_stem = module
                module_dir = bot_dir(code_stacklet, STACKLET_ROOTS)
                class_name = module_stem.capitalize() + "Bot"
                logger.info("Bot {} -> {}/{}.py -> class {}",
                            bot_id, module_dir, module_stem, class_name)

            bots.append({
                "bot_id": bot_id,
                "stacklet_id": stacklet_id,
                "bot_dir": str(module_dir),
                "module_stem": module_stem,
                "class_name": class_name,
                "homeserver": MATRIX_HOMESERVER,
                "user_id": f"@{bot_id}:{MATRIX_SERVER_NAME}",
                "password": password,
                "session_dir": str(session_dir),
                "display_name": decl.get("name", bot_id),
                "room": decl.get("room"),
                "room_topic": decl.get("room_topic"),
                "room_members": decl.get("room_members"),
                "join_rooms": list(decl.get("join_rooms") or []),
                "settings": decl.get("settings", {}),
            })

    return bots


def bot_module(decl, stacklet_id):
    """(stacklet, stem) of the module that answers as a declared account,
    or None when the runner only provisions the account.

    Without `module`, the declaring stacklet's file named after the handle
    minus "-bot": archivist-bot runs archivist.py, class ArchivistBot.
    `module = "<stem>"` names another file of the declaring stacklet,
    `"<stacklet>/<stem>"` one of another stacklet's, shipped or extension.
    The account stays the declaring stacklet's either way: its password,
    its login state, its settings. An empty `module` declares an account
    something outside the runner answers as (the agent, from its own
    container).
    """
    if "module" not in decl:
        return stacklet_id, decl["id"].removesuffix("-bot")
    module = decl["module"].strip()
    if not module:
        return None
    code_stacklet, _, stem = module.rpartition("/")
    return code_stacklet or stacklet_id, stem


async def wait_for_matrix(timeout=None):
    """Wait for Matrix homeserver to be reachable."""
    import urllib.request
    import ssl
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    url = f"{MATRIX_HOMESERVER}/_matrix/client/versions"
    elapsed = 0

    while True:
        try:
            req = urllib.request.Request(url)
            urllib.request.urlopen(req, timeout=5, context=ctx)
            logger.info("Matrix is available at {}", MATRIX_HOMESERVER)
            return True
        except Exception:
            if elapsed == 0:
                logger.info("Waiting for Matrix at {}...", MATRIX_HOMESERVER)
            await asyncio.sleep(10)
            elapsed += 10
            if timeout and elapsed >= timeout:
                return False


def _needs_account_creation(configs):
    """Check which bots don't have a saved session (likely no account yet)."""
    needs = []
    for cfg in configs:
        session_file = Path(cfg["session_dir"]) / f"{cfg['bot_id']}.session.json"
        if not session_file.exists():
            needs.append(cfg)
    return needs


def _ensure_bot_accounts(configs):
    """Create Matrix accounts for new bots and ensure rooms + joins for all.

    Account creation is skipped for bots with saved sessions. Room setup
    and admin user joins always run so new stacklets get their rooms
    immediately.
    """
    admin_user = os.environ.get("MATRIX_ADMIN_USER", "")
    admin_password = os.environ.get("MATRIX_ADMIN_PASSWORD", "")

    if not admin_user or not admin_password:
        logger.warning("No admin credentials — can't create accounts or rooms")
        return

    from accounts import setup_bot_accounts, ensure_rooms

    # Bots with saved sessions already have accounts — only new bots need one
    needs = _needs_account_creation(configs)
    if needs:
        logger.info("Bots needing accounts: {}", ", ".join(c["bot_id"] for c in needs))
        bot_accounts = [{
            "id": c["bot_id"],
            "name": c["display_name"],
            "password": c["password"],
        } for c in needs]
        ok = setup_bot_accounts(
            bot_accounts, MATRIX_HOMESERVER, MATRIX_SERVER_NAME,
            admin_user, admin_password,
        )
        if not ok:
            logger.warning("Account creation failed — bots without sessions won't start")
    else:
        logger.info("All bots have sessions — skipping account creation")

    # Rooms and joins must run every time — a new stacklet may have been
    # enabled since last boot, and its people need to be joined. A parent
    # added to users.toml since then is joined to the rooms for the parents.
    all_bots = [{
        "id": c["bot_id"],
        "room": c.get("room"),
        "room_topic": c.get("room_topic"),
        "room_members": c.get("room_members"),
        "join_rooms": c.get("join_rooms") or [],
    } for c in configs]
    ensure_rooms(
        all_bots, MATRIX_HOMESERVER, MATRIX_SERVER_NAME,
        admin_user, admin_password,
        admin_user_ids=_user_ids("STACK_ADMIN_USER_IDS"),
        parent_user_ids=_user_ids("STACK_PARENT_USER_IDS"),
    )


def _user_ids(env_name):
    """The user IDs in a comma-separated env var core renders, blanks dropped."""
    return [uid.strip() for uid in os.environ.get(env_name, "").split(",") if uid.strip()]


def migrations_of(stacklet_ids):
    """The migrations of these stacklets, where the CLI finds them: shipped
    in the first stacklet root that has the stacklet, recorded in its data
    dir. Read without the code host, from the files and the records."""
    found = []
    for stacklet_id in sorted(stacklet_ids):
        stacklet_dir = next((root / stacklet_id for root in STACKLET_ROOTS
                             if (root / stacklet_id).is_dir()), None)
        if stacklet_dir is not None:
            found.append(Migrations(stacklet_id, stacklet_dir, DATA_DIR / stacklet_id))
    return found


async def hold_until_migrated():
    """Return once no enabled stacklet has a migration left to run.

    `stack up` starts this container before it runs the migrations, so a
    bot launched at once would act with this release's code on data still
    in the shape the previous one left. Held, it misses nothing: what
    arrives meanwhile stays on the room timeline and the bot drains it
    from its cursor when it starts. Commands run in this container with
    `docker exec` are separate processes and are not held, so a migration
    that needs one still runs.
    """
    held = []

    def say(keys):
        held.append(keys)
        logger.info("Holding the bots until these migrations have run: {}", ", ".join(keys))

    await until_migrated(migrations_of(_enabled_stacklets()), say, MIGRATIONS_POLL_SECS)
    if held:
        logger.info("The migrations have run, launching the bots")


def bot_module_path(cfg):
    """The file a discovered bot's module is loaded from, in the bot dir of
    the stacklet that ships the code (`bot_module`)."""
    return Path(cfg["bot_dir"]) / f"{cfg['module_stem']}.py"


def load_bot_class(cfg):
    """The class of a discovered bot, loaded from its module file.

    The module is `stacklets.<id>.bot.<name>` (`stack.stacklet_code`), so
    it imports the rest of its stacklet relatively. Until every bot does,
    the bot's directory goes first on `sys.path`, so the module imports
    its neighbours by their bare names too. Returns None when the
    declaration has no module file; anything the module raises while it
    loads is raised here.
    """
    bot_dir = cfg["bot_dir"]
    if bot_dir not in sys.path:
        sys.path.insert(0, bot_dir)

    module_path = bot_module_path(cfg)
    if not module_path.exists():
        return None

    return getattr(load(Path(bot_dir).parent, module_path), cfg["class_name"])


async def main():
    """Discover bots, wait for Matrix, ensure accounts, run."""
    configs = discover_bots()
    if not configs:
        logger.info("No bots discovered — waiting for stacklets to be enabled")
        # Keep running so the container doesn't restart-loop
        await asyncio.Event().wait()

    logger.info("Discovered {} bot(s): {}", len(configs),
                ", ".join(c["bot_id"] for c in configs))

    # Wait for Matrix
    await wait_for_matrix()

    # Ensure bot accounts exist (best-effort)
    _ensure_bot_accounts(configs)

    await hold_until_migrated()

    # Import and instantiate bots
    tasks = []
    bot_instances = []

    for cfg in configs:
        if cfg["module_stem"] is None:
            continue
        try:
            bot_class = load_bot_class(cfg)
        except Exception as e:
            logger.error("Failed to load {}: {}", cfg["bot_id"], e)
            continue
        if bot_class is None:
            logger.error("Bot module not found: {}", bot_module_path(cfg))
            continue

        bot = bot_class(
            homeserver=cfg["homeserver"],
            user_id=cfg["user_id"],
            password=cfg["password"],
            session_dir=cfg["session_dir"],
            **cfg["settings"],
        )
        # bot.toml's display name is authoritative; the bot applies it to its
        # Matrix profile on launch so renames reach existing accounts too.
        bot.display_name = cfg["display_name"]
        bot_instances.append(bot)
        tasks.append(asyncio.create_task(bot.start()))
        logger.info("Launching {} as {}", bot.name, cfg["user_id"])

    if not tasks:
        logger.error("No bots launched — check logs above")
        await asyncio.Event().wait()

    # Signal handling for clean shutdown
    def shutdown(*_):
        logger.info("Shutting down...")
        for bot in bot_instances:
            asyncio.create_task(bot.stop())

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    logger.info("Bot runner active ({} bot{})", len(tasks), "s" if len(tasks) != 1 else "")
    await asyncio.gather(*tasks, return_exceptions=True)
    logger.info("All bots stopped")


if __name__ == "__main__":
    asyncio.run(main())
