import json
from unittest.mock import MagicMock

import pytest

from qiniu_comfy.nodes.inference import QiniuDecision
from qiniu_comfy.nodes.models import QiniuModels
from qiniu_comfy.qiniu_maas.client import QiniuClient


@pytest.fixture
def gateway(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr(QiniuClient, "from_env", lambda: client)
    return client


def test_model_listing_preserves_pagination(gateway):
    data = {"data": [{"id": "a"}, {"id": "b"}], "has_more": True}
    gateway.request.return_value.__enter__.return_value.json.return_value = data
    endpoint = "/bypass/anthropic/v1/models"
    query = {"after_id": "z", "limit": 2}

    ids, raw = QiniuModels().list_models(endpoint, json.dumps(query))

    assert ids == "a\nb"
    assert json.loads(raw) == data
    gateway.request.assert_called_once_with("GET", endpoint, params=query)


def test_decision_native_parameters(gateway):
    data = {"results": [{"id": "accepted"}]}
    gateway.request.return_value.__enter__.return_value.json.return_value = data
    endpoint = "/v1/systemone"
    body = {"model": "example", "questions": {"x": {"type": "choice"}}}

    result, = QiniuDecision().decide(endpoint, json.dumps(body))

    assert json.loads(result) == data
    gateway.request.assert_called_once_with("POST", endpoint, json=body)
