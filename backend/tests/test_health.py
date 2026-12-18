"""Tests for GET /api/v1/health"""
from __future__ import annotations


def test_health_returns_ok(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert "version" in body


def test_health_has_no_secrets(client):
    r = client.get("/api/v1/health")
    text = r.text
    assert "password" not in text.lower()
    assert "secret" not in text.lower()
    assert "token" not in text.lower()
