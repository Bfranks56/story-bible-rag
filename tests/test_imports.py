"""Regression tests for credential-free imports and lazy OpenAI setup."""

import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import chat
import ingest
import openai_client
import test_search


@pytest.fixture(autouse=True)
def clear_client_cache():
    openai_client.get_openai_client.cache_clear()
    yield
    openai_client.get_openai_client.cache_clear()


def test_imports_do_not_load_configuration_create_clients_or_connect(tmp_path):
    source_dir = Path(__file__).resolve().parents[1] / "src"
    env = os.environ.copy()
    env.pop("OPENAI_API_KEY", None)
    script = """
import os
import socket
import sys
import dotenv
import openai

def forbidden(*args, **kwargs):
    raise AssertionError("import attempted configuration, client creation, or network access")

dotenv.load_dotenv = forbidden
openai.OpenAI = forbidden
socket.socket.connect = forbidden
socket.socket.connect_ex = forbidden
socket.create_connection = forbidden
sys.path.insert(0, sys.argv[1])
import chat, ingest, test_search, search, web_search
assert "OPENAI_API_KEY" not in os.environ
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", script, str(source_dir)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


def test_search_module_package_import_without_source_on_path(tmp_path):
    repo_dir = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env.pop("OPENAI_API_KEY", None)
    script = """
import socket
import sys
import dotenv
import openai

def forbidden(*args, **kwargs):
    raise AssertionError("import attempted configuration, client creation, or network access")

dotenv.load_dotenv = forbidden
openai.OpenAI = forbidden
socket.socket.connect = forbidden
socket.socket.connect_ex = forbidden
socket.create_connection = forbidden
sys.path.insert(0, sys.argv[1])
import src.test_search
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", script, str(repo_dir)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "operation",
    [
        lambda: chat._call_openai_chat("question"),
        lambda: chat.search_story_bible("question"),
        lambda: test_search.search_story_bible("question"),
        lambda: ingest.get_embeddings("text"),
        lambda: ingest.get_embeddings_batch(["text"]),
    ],
)
def test_missing_credentials_fail_clearly_at_operation(operation, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(openai_client, "load_dotenv", lambda: False)
    monkeypatch.setattr(chat, "load_index_and_metadata", lambda: (None, None))
    monkeypatch.setattr(test_search, "load_index_and_metadata", lambda: (None, None))
    monkeypatch.setattr(openai_client, "OpenAI", MagicMock())

    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        operation()
    openai_client.OpenAI.assert_not_called()


def test_configuration_is_loaded_lazily_and_client_is_cached(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("OPENAI_API_KEY=test-key\n")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    load_dotenv = openai_client.load_dotenv
    loader = MagicMock(side_effect=lambda: load_dotenv(dotenv_path=env_file))
    constructor = MagicMock()
    monkeypatch.setattr(openai_client, "load_dotenv", loader)
    monkeypatch.setattr(openai_client, "OpenAI", constructor)

    first = openai_client.get_openai_client()
    assert openai_client.get_openai_client() is first
    loader.assert_called_once_with()
    constructor.assert_called_once_with(api_key="test-key")


def test_existing_environment_takes_precedence_over_dotenv(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("OPENAI_API_KEY=file-key\n")
    monkeypatch.setenv("OPENAI_API_KEY", "environment-key")
    load_dotenv = openai_client.load_dotenv
    monkeypatch.setattr(openai_client, "load_dotenv", lambda: load_dotenv(dotenv_path=env_file))
    constructor = MagicMock()
    monkeypatch.setattr(openai_client, "OpenAI", constructor)

    openai_client.get_openai_client()
    constructor.assert_called_once_with(api_key="environment-key")


def test_missing_key_can_be_supplied_after_a_failed_attempt(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(openai_client, "load_dotenv", lambda: False)
    constructor = MagicMock()
    monkeypatch.setattr(openai_client, "OpenAI", constructor)

    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        openai_client.get_openai_client()
    monkeypatch.setenv("OPENAI_API_KEY", "later-key")
    assert openai_client.get_openai_client() is constructor.return_value
    constructor.assert_called_once_with(api_key="later-key")


@pytest.mark.parametrize("module", [chat, test_search])
def test_search_uses_existing_embedding_model_and_result_contract(module, monkeypatch):
    client = MagicMock()
    client.embeddings.create.return_value = SimpleNamespace(
        data=[SimpleNamespace(embedding=[1.0, 0.0])]
    )
    index = MagicMock()
    index.search.return_value = (np.array([[0.75]]), np.array([[0]]))
    monkeypatch.setattr(module, "get_openai_client", lambda: client)
    monkeypatch.setattr(module, "load_index_and_metadata", lambda: (index, [{"header": "Origins"}]))

    assert module.search_story_bible("question", k=1) == [
        {"header": "Origins", "similarity_score": 0.75}
    ]
    client.embeddings.create.assert_called_once_with(
        input="question", model="text-embedding-3-small"
    )


def test_ingestion_embedding_contracts_and_api_errors(monkeypatch):
    client = MagicMock()
    client.embeddings.create.return_value = SimpleNamespace(
        data=[SimpleNamespace(embedding=[0.1, 0.2])]
    )
    monkeypatch.setattr(ingest, "get_openai_client", lambda: client)

    assert ingest.get_embeddings("text") == [0.1, 0.2]
    client.embeddings.create.assert_called_with(input="text", model="text-embedding-3-small")
    assert ingest.get_embeddings_batch(["text"], model="custom") == [[0.1, 0.2]]
    client.embeddings.create.assert_called_with(input=["text"], model="custom")
    client.embeddings.create.side_effect = ValueError("API error")
    assert ingest.get_embeddings("text") is None
    assert ingest.get_embeddings_batch(["text"]) is None
