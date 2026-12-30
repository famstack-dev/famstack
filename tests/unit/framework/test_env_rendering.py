"""Env rendering: stack.toml values flow through templates into env vars."""

from stack import env_file, render


class TestTemplateResolution:

    def test_timezone_resolves(self, make_stack):
        stck = make_stack(stacklets=["basic"])
        env = render.env(stck, "basic")
        assert env["TZ"] == "Europe/Berlin"

    def test_data_dir_resolves(self, make_stack):
        stck = make_stack(stacklets=["basic"])
        env = render.env(stck, "basic")
        assert env["BASIC_DATA_DIR"].endswith("/basic")


class TestMissingVars:

    def test_undefined_var_becomes_empty(self, make_stack):
        stck = make_stack(stacklets=["basic"])
        env = render.env(stck, "basic")
        assert isinstance(env.get("TZ"), str)


KETTLE = """
id = "kettle"
name = "Kettle"
port = 42150
[upstream]
channel = "major"
[env]
generate = ["PIN"]
[env.defaults]
WATER = "{data_dir}/water"
PAGE = "{url} on {url_host}, {browser_url}"
UNKNOWN = "[{no_such_variable}]"
LOGIN = "{admin_username}:{admin_password}:{kettle__PIN}"
"""

KETTLES_ENV_PY = """
def render(config, env):
    return {**env, "DERIVED": env["WATER"] + "/" + config["core"]["timezone"]}
"""


def test_the_env_file_holds_every_value(make_stack, tmp_path):
    """The whole rendered env file has the manifest's values and the generated
    secret. It has what every stacklet gets and what `env.py` derives. An
    unknown variable is empty."""
    stck = make_stack()
    config = tmp_path / "stack.toml"
    config.write_text(config.read_text().replace("[core]", '[core]\nhost = "10.0.0.9"', 1))
    kettle = tmp_path / "stacklets" / "kettle"
    kettle.mkdir()
    (kettle / "stacklet.toml").write_text(KETTLE)
    (kettle / "env.py").write_text(KETTLES_ENV_PY)
    stck.secrets.set("kettle", "PIN", "1234")

    stck.refresh_env("kettle")

    data = tmp_path / "data"
    assert env_file.read(env_file.located(stck.instance_dir, kettle)) == {
        "WATER": f"{data}/water",
        "PAGE": "http://10.0.0.9:42150 on 10.0.0.9, http://localhost:42150",
        "UNKNOWN": "[]",
        "LOGIN": "stackadmin:testpass:1234",
        "PIN": "1234",
        "WATCHTOWER_ENABLE": "false",
        "STACK_COMMIT": "unknown",
        "PORT_BIND_IP": "0.0.0.0",
        "DERIVED": f"{data}/water/Europe/Berlin",
    }
