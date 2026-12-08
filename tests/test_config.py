"""Config comes from the environment, topped up from a dotenv file (fake values only)."""
from financeer.config import load_config


def test_dotenv_file_fills_in_missing_variables_but_never_overrides(tmp_path):
    dotenv = tmp_path / "dotenv"
    dotenv.write_text(
        "# a comment\n"
        "PLAID_CLIENT_ID=fake-client-from-file\n"
        'PLAID_SECRET="fake-secret-from-file"\n'
        "PLAID_ENV=sandbox\n"
    )
    environ = {"PLAID_ENV": "production"}

    config = load_config(environ, dotenv_path=dotenv)

    assert config.plaid_client_id == "fake-client-from-file"
    assert config.plaid_secret == "fake-secret-from-file"
    assert config.plaid_env == "production"


def test_defaults_without_a_dotenv_file(tmp_path):
    config = load_config({}, dotenv_path=tmp_path / "missing")

    assert config.plaid_env == "production"
    assert config.plaid_access_token == ""
    assert config.plaid_redirect_uri == ""
    assert config.data_dir.name == "data"
    assert config.db_path.parent == config.data_dir
