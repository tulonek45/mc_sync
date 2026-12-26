import os
import keyring

SERVICE_NAME = "mc_sync"
TOKEN_KEY = "USER_TOKEN"


def load_token_to_env() -> str | None:
    token = keyring.get_password(SERVICE_NAME, TOKEN_KEY)
    if token:
        os.environ[TOKEN_KEY] = token
    return token


def store_token(token: str):
    keyring.set_password(SERVICE_NAME, TOKEN_KEY, token)
    os.environ[TOKEN_KEY] = token


def get_token() -> str | None:
    return os.getenv(TOKEN_KEY) or load_token_to_env()


def clear_token():
    try:
        keyring.delete_password(SERVICE_NAME, TOKEN_KEY)
    except keyring.errors.PasswordDeleteError:
        pass
    if TOKEN_KEY in os.environ:
        del os.environ[TOKEN_KEY]


load_token_to_env()
