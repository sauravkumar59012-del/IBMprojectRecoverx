"""Unit and mocked integration tests for RECOVERX Google Drive connector & OAuth 2.0 PKCE."""

from __future__ import annotations

import base64
import hashlib
import json
import sys
import types
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.config import get_settings
from app.connectors.base import (
    BackupItemData,
    Capability,
    ConnectorError,
    ItemNotFoundError,
    PermissionDeniedError,
    RateLimitError,
    TokenExpiredError,
    UnsupportedItemError,
)
from app.connectors.gdrive import GoogleDriveConnector
from app.core.hashing import hash_bytes, hash_file
from app.core.token_store import (
    TokenRecord,
    TokenStorageCorruptError,
    TokenStorageUnavailableError,
    TokenStore,
    _dpapi_available,
)
from app.models.orm import AuditEvent
from app.services import gdrive_oauth_service


def _configure_fake_oauth(monkeypatch, tmp_path: Path) -> None:
    data_dir = tmp_path / "recoverx_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("RECOVERX_DATA_DIR", str(data_dir))
    monkeypatch.setenv("RECOVERX_GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setenv("RECOVERX_GOOGLE_CLIENT_SECRET", "test-super-secret-value")
    monkeypatch.setenv(
        "RECOVERX_GOOGLE_REDIRECT_URI",
        "http://localhost:8000/api/v1/connectors/gdrive/oauth/callback",
    )
    monkeypatch.setenv("RECOVERX_FRONTEND_URL", "http://localhost:5173")
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _isolate_token_store_backend(monkeypatch):
    """Isolate tests onto temporary AES-GCM files instead of host OS Credential Manager."""
    monkeypatch.setattr(TokenStore, "_detect_backend", staticmethod(lambda: "aes_gcm"))


class TestPKCEAndState:
    def test_pkce_s256_challenge_matches_rfc7636(self):
        verifier = gdrive_oauth_service.generate_code_verifier()
        assert 43 <= len(verifier) <= 128
        challenge = gdrive_oauth_service.derive_code_challenge(verifier)
        expected = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
            .rstrip(b"=")
            .decode("ascii")
        )
        assert challenge == expected
        assert "=" not in challenge

    def test_authorization_url_uses_least_privilege_readonly_scope(self, monkeypatch, tmp_path):
        _configure_fake_oauth(monkeypatch, tmp_path)
        store = gdrive_oauth_service.OAuthStateStore()
        url, state = gdrive_oauth_service.build_authorization_url(state_store=store)
        parsed = urlparse(url)
        qs = parse_qs(parsed.query)

        assert parsed.scheme == "https"
        assert parsed.netloc == "accounts.google.com"
        assert qs["scope"] == [gdrive_oauth_service.GDRIVE_READONLY_SCOPE]
        assert qs["code_challenge_method"] == ["S256"]
        assert qs["access_type"] == ["offline"]
        assert qs["state"] == [state]
        assert "test-super-secret-value" not in url

        # State is single-use
        verifier = store.pop(state)
        assert verifier is not None
        assert store.pop(state) is None

    def test_state_store_rejects_expired_state(self):
        store = gdrive_oauth_service.OAuthStateStore(ttl_seconds=-1)
        store.put("state-expired", "verifier-123")
        assert store.pop("state-expired") is None


class TestTokenStore:
    def test_token_record_redacts_secrets_in_repr_and_str(self):
        rec = TokenRecord(
            access_token="ya29.real-access-secret",
            refresh_token="1//real-refresh-secret",
            account_email="user@example.com",
        )
        text = f"{rec!r} {rec!s}"
        assert "ya29.real-access-secret" not in text
        assert "1//real-refresh-secret" not in text
        assert "REDACTED" in text

    def test_fail_closed_when_no_encrypted_backend_available(self, tmp_path):
        store = TokenStore(secrets_dir=tmp_path / "secrets", backend="unavailable")
        rec = TokenRecord(access_token="ya29.secret", refresh_token="1//refresh")
        with pytest.raises(TokenStorageUnavailableError):
            store.save(rec)
        assert store.load() is None

    def test_dpapi_encrypted_roundtrip_stores_no_plaintext(self, tmp_path):
        if not _dpapi_available():
            pytest.skip("DPAPI backend is only available on Windows")

        secrets_dir = tmp_path / "secrets"
        store = TokenStore(secrets_dir=secrets_dir, backend="dpapi")
        rec = TokenRecord(
            access_token="ya29.secret-dpapi-token-value",
            refresh_token="1//secret-dpapi-refresh-value",
            expires_at=datetime.now(UTC) + timedelta(hours=1),
            scope=gdrive_oauth_service.GDRIVE_READONLY_SCOPE,
            account_email="backup@example.com",
        )
        store.save(rec)

        dpapi_files = list(secrets_dir.glob("*.dpapi"))
        assert len(dpapi_files) == 1
        raw_bytes = dpapi_files[0].read_bytes()
        assert b"ya29.secret-dpapi-token-value" not in raw_bytes
        assert b"1//secret-dpapi-refresh-value" not in raw_bytes

        loaded = store.load()
        assert loaded is not None
        assert loaded.access_token == "ya29.secret-dpapi-token-value"  # noqa: S105
        assert loaded.refresh_token == "1//secret-dpapi-refresh-value"  # noqa: S105
        assert loaded.account_email == "backup@example.com"

        store.delete()
        assert store.load() is None


class TestGoogleDriveConnector:
    def test_capabilities_exclude_local_copy(self):
        conn = GoogleDriveConnector(
            source_id="src-1",
            root_path="gdrive://root",
            token_provider=lambda _r: "tok",
        )
        assert Capability.LIST_ITEMS in conn.capabilities
        assert Capability.GET_METADATA in conn.capabilities
        assert Capability.DOWNLOAD in conn.capabilities
        assert Capability.GET_VERSIONS in conn.capabilities
        assert Capability.COPY not in conn.capabilities

    def test_pagination_nested_paths_workspace_docs_and_checkpoints(self):
        pages_seen: list[str | None] = []

        def handler(request: httpx.Request) -> httpx.Response:
            assert request.headers["Authorization"] == "Bearer tok-1"
            token = request.url.params.get("pageToken")
            if token is None:
                return httpx.Response(
                    200,
                    json={
                        "nextPageToken": "page-2",
                        "files": [
                            {
                                "id": "fld-docs",
                                "name": "Finance",
                                "mimeType": "application/vnd.google-apps.folder",
                                "parents": ["root"],
                            },
                            {
                                "id": "file-1",
                                "name": "ledger.csv",
                                "mimeType": "text/csv",
                                "size": "42",
                                "modifiedTime": "2026-12-01T10:00:00Z",
                                "headRevisionId": "rev-1",
                                "parents": ["fld-docs"],
                            },
                        ],
                    },
                )
            return httpx.Response(
                200,
                json={
                    "files": [
                        {
                            "id": "file-doc",
                            "name": "Quarterly Notes",
                            "mimeType": "application/vnd.google-apps.document",
                            "modifiedTime": "2026-12-02T10:00:00Z",
                            "parents": ["fld-docs"],
                        },
                        {
                            "id": "file-dup-1",
                            "name": "../../evil.txt",
                            "mimeType": "text/plain",
                            "size": "10",
                            "modifiedTime": "2026-12-03T10:00:00Z",
                            "parents": ["root"],
                        },
                    ],
                },
            )

        client = httpx.Client(transport=httpx.MockTransport(handler))
        conn = GoogleDriveConnector(
            source_id="src-1",
            root_path="gdrive://root",
            token_provider=lambda _r: "tok-1",
            http_client=client,
        )
        items = conn.list_items(checkpoint_cb=pages_seen.append)
        assert pages_seen == ["page-2", None]

        by_id = {it.item_id: it for it in items}
        assert by_id["file-1"].relative_path == "Finance/ledger.csv"
        assert by_id["file-1"].content_available is True
        assert by_id["file-1"].size_bytes == 42
        assert by_id["file-1"].version_id == "rev-1"

        assert by_id["file-doc"].relative_path == "Finance/Quarterly Notes"
        assert by_id["file-doc"].content_available is False
        assert by_id["file-doc"].size_bytes == 0

        # Traversal characters flattened/sanitized into a single safe filename component
        rel_bad = by_id["file-dup-1"].relative_path
        assert "/" not in rel_bad
        assert ".." not in rel_bad.split("/")

    def test_folder_scoped_source_filters_outside_items(self):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/files/target-folder"):
                return httpx.Response(
                    200,
                    json={
                        "id": "target-folder",
                        "name": "Backups",
                        "mimeType": "application/vnd.google-apps.folder",
                        "trashed": False,
                    },
                )
            return httpx.Response(
                200,
                json={
                    "files": [
                        {
                            "id": "in-file",
                            "name": "keep.bin",
                            "mimeType": "application/octet-stream",
                            "size": "5",
                            "modifiedTime": "2026-12-01T10:00:00Z",
                            "parents": ["target-folder"],
                        },
                        {
                            "id": "out-file",
                            "name": "ignore.bin",
                            "mimeType": "application/octet-stream",
                            "size": "5",
                            "modifiedTime": "2026-12-01T10:00:00Z",
                            "parents": ["other-folder"],
                        },
                    ]
                },
            )

        client = httpx.Client(transport=httpx.MockTransport(handler))
        conn = GoogleDriveConnector(
            source_id="src-fld",
            root_path="gdrive://folder/target-folder",
            token_provider=lambda _r: "tok-1",
            http_client=client,
        )
        conn.validate_config()
        items = conn.list_items()
        assert [it.relative_path for it in items] == ["keep.bin"]

    def test_rate_limit_retry_after_and_401_token_refresh(self):
        calls = {"count": 0, "tokens": []}
        sleeps: list[float] = []

        def token_provider(force_refresh: bool) -> str:
            return "fresh-tok" if force_refresh else "stale-tok"

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            calls["tokens"].append(request.headers["Authorization"])
            if calls["count"] == 1:
                return httpx.Response(401, json={"error": "invalid_token"})
            if calls["count"] == 2:
                return httpx.Response(429, headers={"Retry-After": "2"}, json={})
            return httpx.Response(200, json={"files": []})

        client = httpx.Client(transport=httpx.MockTransport(handler))
        conn = GoogleDriveConnector(
            source_id="src-1",
            root_path="gdrive://root",
            token_provider=token_provider,
            http_client=client,
            sleep_fn=sleeps.append,
        )
        assert conn.list_items() == []
        assert calls["tokens"] == ["Bearer stale-tok", "Bearer fresh-tok", "Bearer fresh-tok"]
        assert sleeps == [2.0]

    def test_exhausted_rate_limit_and_error_mappings(self):
        def handler_429(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(429, headers={"Retry-After": "0"})

        conn_429 = GoogleDriveConnector(
            source_id="src-1",
            token_provider=lambda _r: "tok",
            http_client=httpx.Client(transport=httpx.MockTransport(handler_429)),
            sleep_fn=lambda _s: None,
        )
        with pytest.raises(RateLimitError):
            conn_429.list_items()

        def handler_403(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(403, json={"error": {"errors": [{"reason": "forbidden"}]}})

        conn_403 = GoogleDriveConnector(
            source_id="src-1",
            token_provider=lambda _r: "tok",
            http_client=httpx.Client(transport=httpx.MockTransport(handler_403)),
        )
        with pytest.raises(PermissionDeniedError):
            conn_403.get_item_metadata("file-1")

        def handler_404(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(404, json={"error": "not_found"})

        conn_404 = GoogleDriveConnector(
            source_id="src-1",
            token_provider=lambda _r: "tok",
            http_client=httpx.Client(transport=httpx.MockTransport(handler_404)),
        )
        with pytest.raises(ItemNotFoundError):
            conn_404.get_item_metadata("file-1")

    def test_download_to_test_area_size_limit_and_unsupported_doc(self, tmp_path):
        payload = b"RECOVERX-GDRIVE-CONTENT-12345"

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/revisions"):
                return httpx.Response(
                    200,
                    json={
                        "revisions": [
                            {"id": "rev-1", "modifiedTime": "2026-12-01T00:00:00Z", "size": "29"}
                        ]
                    },
                )
            return httpx.Response(200, content=payload)

        conn = GoogleDriveConnector(
            source_id="src-1",
            token_provider=lambda _r: "tok",
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
            max_file_size_bytes=1024,
        )

        # Versions check
        versions = conn.get_versions("file-1")
        assert len(versions) == 1
        assert versions[0].version_id == "rev-1"

        # Normal download + SHA-256 verification
        item = BackupItemData(
            source_id="src-1",
            provider="gdrive",
            item_id="file-1",
            relative_path="nested/report.txt",
            size_bytes=len(payload),
            modified_at=datetime.now(UTC),
            content_available=True,
        )
        dest_dir = tmp_path / "drill_test_area"
        dest_dir.mkdir()
        restored = conn.download_to_test_area(item, dest_dir)
        assert restored.is_relative_to(dest_dir.resolve())
        assert hash_file(restored) == hash_bytes(payload)

        # Google Workspace doc blocked cleanly
        doc_item = BackupItemData(
            source_id="src-1",
            provider="gdrive",
            item_id="doc-1",
            relative_path="Notes",
            size_bytes=0,
            modified_at=datetime.now(UTC),
            content_available=False,
        )
        with pytest.raises(UnsupportedItemError):
            conn.download_to_test_area(doc_item, dest_dir)

        # Oversized stream rejected mid-download with partial file cleaned up
        small_limit_conn = GoogleDriveConnector(
            source_id="src-1",
            token_provider=lambda _r: "tok",
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
            max_file_size_bytes=5,
        )
        with pytest.raises(ConnectorError, match="maximum allowed size"):
            small_limit_conn.download_to_test_area(item, dest_dir)


class TestGoogleDriveEndToEndAPI:
    def test_status_when_unconfigured_and_503_on_start(self, client, monkeypatch):
        monkeypatch.setenv("RECOVERX_GOOGLE_CLIENT_ID", "")
        monkeypatch.setenv("RECOVERX_GOOGLE_CLIENT_SECRET", "")
        get_settings.cache_clear()

        status_res = client.get("/api/v1/connectors/gdrive/status")
        assert status_res.status_code == 200
        body = status_res.json()
        assert body["configured"] is False
        assert body["status"] == "not_configured"
        assert "RECOVERX_GOOGLE_CLIENT_ID" in (body.get("error_detail") or "")
        assert "RECOVERX_GOOGLE_CLIENT_SECRET" in (body.get("error_detail") or "")

        start_res = client.post("/api/v1/connectors/gdrive/oauth/start", json={})
        assert start_res.status_code == 503
        assert "RECOVERX_GOOGLE_CLIENT_ID" in start_res.json()["detail"]

        # Partial config (client ID set without secret) stays not_configured and leaks no ID
        monkeypatch.setenv("RECOVERX_GOOGLE_CLIENT_ID", "partial-client-id-value")
        get_settings.cache_clear()
        partial_res = client.get("/api/v1/connectors/gdrive/status")
        assert partial_res.status_code == 200
        partial_body = partial_res.json()
        assert partial_body["configured"] is False
        assert "RECOVERX_GOOGLE_CLIENT_SECRET" in (partial_body.get("error_detail") or "")
        assert "partial-client-id-value" not in partial_res.text

    def test_full_oauth_scan_manifest_drill_disconnect_and_zero_token_leakage(
        self, client, db, tmp_path, monkeypatch
    ):
        _configure_fake_oauth(monkeypatch, tmp_path)
        good_bytes = b"recoverx-drive-verified-payload"
        tampered_v1 = b"recoverx-original-manifest-bytes"
        tampered_v2 = b"recoverx-corrupted-cloud-bytes!!"
        serve_tampered = {"flag": False}

        def mock_google_handler(request: httpx.Request) -> httpx.Response:
            url_str = str(request.url)
            if url_str.startswith("https://oauth2.googleapis.com/token"):
                return httpx.Response(
                    200,
                    json={
                        "access_token": "ya29.mock-access-secret-xyz",
                        "refresh_token": "1//mock-refresh-secret-xyz",
                        "expires_in": 3600,
                        "scope": gdrive_oauth_service.GDRIVE_READONLY_SCOPE,
                        "token_type": "Bearer",
                    },
                )
            if url_str.startswith("https://oauth2.googleapis.com/revoke"):
                return httpx.Response(200, json={})
            if "/drive/v3/about" in url_str:
                return httpx.Response(
                    200,
                    json={"user": {"emailAddress": "demo-owner@example.com"}},
                )
            if (
                request.url.path.endswith("/drive/v3/files")
                and request.url.params.get("alt") != "media"
            ):
                return httpx.Response(
                    200,
                    json={
                        "files": [
                            {
                                "id": "gd-good-1",
                                "name": "good.txt",
                                "mimeType": "text/plain",
                                "size": str(len(good_bytes)),
                                "modifiedTime": "2026-12-10T00:00:00Z",
                                "headRevisionId": "r1",
                                "parents": ["root"],
                            },
                            {
                                "id": "gd-bad-2",
                                "name": "tampered.bin",
                                "mimeType": "application/octet-stream",
                                "size": str(len(tampered_v1)),
                                "modifiedTime": "2026-12-10T00:00:00Z",
                                "headRevisionId": "r2",
                                "parents": ["root"],
                            },
                            {
                                "id": "gd-doc-3",
                                "name": "MeetingDoc",
                                "mimeType": "application/vnd.google-apps.document",
                                "modifiedTime": "2026-12-10T00:00:00Z",
                                "parents": ["root"],
                            },
                        ]
                    },
                )
            if request.url.path.endswith("/gd-good-1") and request.url.params.get("alt") == "media":
                return httpx.Response(200, content=good_bytes)
            if request.url.path.endswith("/gd-bad-2") and request.url.params.get("alt") == "media":
                return httpx.Response(
                    200, content=tampered_v2 if serve_tampered["flag"] else tampered_v1
                )
            return httpx.Response(404, json={"error": "not_found"})

        mock_client = httpx.Client(transport=httpx.MockTransport(mock_google_handler))

        # Patch httpx.Client inside OAuth service and Drive connector to use MockTransport
        orig_exchange = gdrive_oauth_service.exchange_code_for_tokens
        monkeypatch.setattr(
            gdrive_oauth_service,
            "exchange_code_for_tokens",
            lambda session, code, state: orig_exchange(
                session, code, state, http_client=mock_client
            ),
        )
        monkeypatch.setattr(
            "app.connectors.gdrive.GoogleDriveConnector._client",
            lambda self: (mock_client, False),
        )

        # 1. Start OAuth
        start_res = client.post("/api/v1/connectors/gdrive/oauth/start", json={})
        assert start_res.status_code == 200
        auth_url = start_res.json()["authorization_url"]
        state = parse_qs(urlparse(auth_url).query)["state"][0]

        # 2. Invalid state rejected cleanly
        bad_cb = client.get(
            "/api/v1/connectors/gdrive/oauth/callback",
            params={"code": "abc", "state": "forged-state", "format": "json"},
        )
        assert bad_cb.status_code == 400

        # 3. Valid callback completes OAuth & redirects or returns JSON
        cb_res = client.get(
            "/api/v1/connectors/gdrive/oauth/callback",
            params={"code": "valid-auth-code", "state": state, "format": "json"},
        )
        assert cb_res.status_code == 200
        assert cb_res.json()["status"] == "connected"
        assert cb_res.json()["account_email"] == "demo-owner@example.com"
        assert "ya29.mock-access-secret-xyz" not in cb_res.text

        # 4. Status reflects real connection without leaking tokens
        status_res = client.get("/api/v1/connectors/gdrive/status")
        assert status_res.status_code == 200
        assert status_res.json()["status"] == "connected"
        assert status_res.json()["account_email"] == "demo-owner@example.com"
        assert "ya29.mock-access-secret-xyz" not in status_res.text
        assert "1//mock-refresh-secret-xyz" not in status_res.text

        # 5. Register Google Drive source
        src_res = client.post(
            "/api/v1/sources/gdrive",
            json={"name": "Test Google Drive"},
        )
        assert src_res.status_code == 201, src_res.text
        src_data = src_res.json()
        assert src_data["provider"] == "gdrive"
        assert src_data["root_path"] == "gdrive://root"
        assert "download_to_test_area" in src_data["capabilities"]
        source_id = src_data["id"]

        # 6. Run Drive scan (runs synchronously under TestClient or via background tasks)
        scan_res = client.post(f"/api/v1/sources/{source_id}/scan", json={})
        assert scan_res.status_code == 202
        scan_id = scan_res.json()["scan_id"]

        scan_poll = client.get(f"/api/v1/sources/{source_id}/scans/{scan_id}")
        assert scan_poll.status_code == 200
        assert scan_poll.json()["status"] == "COMPLETE"
        assert scan_poll.json()["item_count"] == 3

        # 7. Create reference manifest while tampered_v1 matches
        man_res = client.post(
            "/api/v1/manifests",
            json={"source_id": source_id, "scan_id": scan_id, "name": "Drive Ref v1"},
        )
        assert man_res.status_code == 201
        manifest_id = man_res.json()["id"]

        # 8. Flip remote file bytes to trigger SHA-256 FAIL on gd-bad-2
        serve_tampered["flag"] = True
        items_res = client.get(f"/api/v1/sources/{source_id}/items")
        assert items_res.status_code == 200
        item_ids = [it["id"] for it in items_res.json()["items"]]
        assert len(item_ids) == 3

        drill_res = client.post(
            "/api/v1/drills",
            json={
                "source_id": source_id,
                "scan_id": scan_id,
                "manifest_id": manifest_id,
                "item_ids": item_ids,
            },
        )
        assert drill_res.status_code == 202
        drill_id = drill_res.json()["drill_id"]

        drill_detail = client.get(f"/api/v1/drills/{drill_id}")
        assert drill_detail.status_code == 200
        d = drill_detail.json()
        assert d["status"] == "COMPLETE"
        assert d["pass_count"] == 1
        assert d["fail_count"] == 1
        assert d["unsupported_count"] == 1
        assert d["error_count"] == 0

        # 8b. Coverage check including unsupported Workspace file
        cov_res = client.post(
            "/api/v1/coverage/check",
            json={"source_id": source_id, "manifest_id": manifest_id},
        )
        assert cov_res.status_code == 200
        cov_data = cov_res.json()
        assert cov_data["total_in_manifest"] == 3
        assert cov_data["present"] == 3
        assert cov_data["missing"] == 0
        cov_paths = {it["relative_path"]: it["status"] for it in cov_data["items"]}
        assert cov_paths["MeetingDoc"] == "PRESENT"

        # 8c. JSON report export includes unsupported_count
        reports_res = client.get("/api/v1/reports")
        assert reports_res.status_code == 200
        report_id = reports_res.json()["reports"][0]["id"]
        export_res = client.get(f"/api/v1/reports/{report_id}/export?format=json")
        assert export_res.status_code == 200
        exported = export_res.json()
        assert exported["drill"]["unsupported_count"] == 1
        exported_statuses = {it["relative_path"]: it["status"] for it in exported["items"]}
        assert exported_statuses["MeetingDoc"] == "UNSUPPORTED"

        # 9. Zero token leakage check across audit logs & reports
        audits = db.query(AuditEvent).all()
        joined_audit = json.dumps([a.description for a in audits])
        assert "ya29.mock-access-secret-xyz" not in joined_audit
        assert "1//mock-refresh-secret-xyz" not in joined_audit
        assert "test-super-secret-value" not in joined_audit

        # 10. Disconnect removes token & updates status
        disc_res = client.post("/api/v1/connectors/gdrive/disconnect", json={})
        assert disc_res.status_code == 200
        assert disc_res.json()["status"] == "disconnected"
        assert client.get("/api/v1/connectors/gdrive/status").json()["status"] == "disconnected"

        # 11. Local folder source still works cleanly alongside Google Drive
        local_dir = tmp_path / "local_backup"
        local_dir.mkdir()
        (local_dir / "hello.txt").write_text("local-ok", encoding="utf-8")
        monkeypatch.setenv("RECOVERX_ALLOWED_ROOTS", str(tmp_path))
        get_settings.cache_clear()
        local_res = client.post(
            "/api/v1/sources/local",
            json={"name": "Local Regression Source", "root_path": str(local_dir)},
        )
        assert local_res.status_code == 201
        assert local_res.json()["provider"] == "local"


class TestPhase5Priority1Hardening:
    def test_corrupted_token_raises_typed_error_and_safe_status(
        self, client, db, tmp_path, monkeypatch
    ):
        _configure_fake_oauth(monkeypatch, tmp_path)
        store = TokenStore(secrets_dir=get_settings().secrets_dir, backend="aes_gcm")
        bad_file = get_settings().secrets_dir / "gdrive_default.enc"
        bad_file.parent.mkdir(parents=True, exist_ok=True)
        bad_file.write_bytes(b"not-a-valid-encrypted-blob-at-all")

        with pytest.raises(TokenStorageCorruptError):
            store.load()

        dpapi_store = TokenStore(secrets_dir=get_settings().secrets_dir, backend="dpapi")
        dpapi_bad = get_settings().secrets_dir / "gdrive_default.dpapi"
        dpapi_bad.write_bytes(b"corrupted-dpapi-blob")
        with pytest.raises(TokenStorageCorruptError):
            dpapi_store.load()

        # Status endpoint never returns HTTP 500 and surfaces reconnect guidance
        res = client.get("/api/v1/connectors/gdrive/status")
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "token_expired"
        assert "corrupted" in (body.get("error_detail") or "").lower()
        assert "reconnect" in (body.get("error_detail") or "").lower()

        # Refresh / connector token lookup fails cleanly with TokenExpiredError
        with pytest.raises(TokenExpiredError, match="corrupted"):
            gdrive_oauth_service.get_valid_access_token(token_store=store)

        # Registering Drive source fails cleanly with 422 (never 500)
        src_err = client.post("/api/v1/sources/gdrive", json={"name": "Corrupt Drive"})
        assert src_err.status_code == 422

        # Disconnect deletes corrupted token cleanly
        disc = gdrive_oauth_service.disconnect(db, token_store=store)
        assert disc["status"] == "disconnected"
        assert not bad_file.exists()

    def test_token_expired_status_without_refresh_token(self, client, tmp_path, monkeypatch):
        _configure_fake_oauth(monkeypatch, tmp_path)
        store = TokenStore(secrets_dir=get_settings().secrets_dir)
        if store.backend_name == "unavailable":
            pytest.skip("No encrypted token backend available on host")

        expired_rec = TokenRecord(
            access_token="ya29.expired-no-refresh",  # noqa: S106
            refresh_token=None,
            expires_at=datetime.now(UTC) - timedelta(minutes=10),
            scope=gdrive_oauth_service.GDRIVE_READONLY_SCOPE,
            account_email="expired@example.com",
        )
        store.save(expired_rec)

        res = client.get("/api/v1/connectors/gdrive/status")
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "token_expired"
        assert body["account_email"] == "expired@example.com"
        assert "ya29.expired-no-refresh" not in res.text
        assert "reconnect" in (body.get("error_detail") or "").lower()

    def test_oauth_callback_browser_redirects_and_access_denied(
        self, client, db, tmp_path, monkeypatch
    ):
        _configure_fake_oauth(monkeypatch, tmp_path)

        def handler(request: httpx.Request) -> httpx.Response:
            if str(request.url).startswith("https://oauth2.googleapis.com/token"):
                return httpx.Response(
                    200,
                    json={
                        "access_token": "ya29.redirect-secret",
                        "refresh_token": "1//redirect-refresh",
                        "expires_in": 3600,
                        "scope": gdrive_oauth_service.GDRIVE_READONLY_SCOPE,
                    },
                )
            return httpx.Response(
                200, json={"user": {"emailAddress": "redir@example.com"}}
            )

        mock_client = httpx.Client(transport=httpx.MockTransport(handler))
        orig_exchange = gdrive_oauth_service.exchange_code_for_tokens
        monkeypatch.setattr(
            gdrive_oauth_service,
            "exchange_code_for_tokens",
            lambda session, code, state: orig_exchange(
                session, code, state, http_client=mock_client
            ),
        )

        # 1. Start OAuth to register valid single-use state
        start = client.post("/api/v1/connectors/gdrive/oauth/start", json={})
        assert start.status_code == 200
        state = parse_qs(urlparse(start.json()["authorization_url"]).query)["state"][0]

        # 2. Browser redirect on success (302 to frontend /sources?gdrive=connected)
        redir_ok = client.get(
            "/api/v1/connectors/gdrive/oauth/callback",
            params={"code": "browser-code", "state": state},
            headers={"Accept": "text/html"},
            follow_redirects=False,
        )
        assert redir_ok.status_code == 302
        assert redir_ok.headers["location"] == "http://localhost:5173/sources?gdrive=connected"
        assert "ya29.redirect-secret" not in redir_ok.headers["location"]

        # 3. OAuth callback with error=access_denied (browser redirect & JSON)
        redir_denied = client.get(
            "/api/v1/connectors/gdrive/oauth/callback",
            params={"error": "access_denied"},
            headers={"Accept": "text/html"},
            follow_redirects=False,
        )
        assert redir_denied.status_code == 302
        assert (
            redir_denied.headers["location"]
            == "http://localhost:5173/sources?gdrive=error&reason=access_denied"
        )

        json_denied = client.get(
            "/api/v1/connectors/gdrive/oauth/callback",
            params={"error": "access_denied", "format": "json"},
        )
        assert json_denied.status_code == 400
        assert json_denied.json()["reason"] == "access_denied"

        auth_failures = (
            db.query(AuditEvent)
            .filter(AuditEvent.event_type == "CLOUD_AUTH_FAILED")
            .count()
        )
        assert auth_failures >= 2

    def test_invalid_gdrive_source_registration_returns_422_400_409(
        self, client, tmp_path, monkeypatch
    ):
        _configure_fake_oauth(monkeypatch, tmp_path)

        # 1. Not connected -> 422
        unconn = client.post("/api/v1/sources/gdrive", json={"name": "Drive Unconnected"})
        assert unconn.status_code == 422

        # Save a valid token in store for subsequent checks
        store = TokenStore(secrets_dir=get_settings().secrets_dir)
        if store.backend_name == "unavailable":
            pytest.skip("No encrypted token backend available on host")
        store.save(
            TokenRecord(
                access_token="ya29.valid",  # noqa: S106
                refresh_token="1//valid",  # noqa: S106
                expires_at=datetime.now(UTC) + timedelta(hours=1),
                scope=gdrive_oauth_service.GDRIVE_READONLY_SCOPE,
            )
        )

        # 2. Invalid folder_id syntax -> 400
        bad_id = client.post(
            "/api/v1/sources/gdrive",
            json={"name": "Bad Folder", "folder_id": "../../escape!"},
        )
        assert bad_id.status_code == 400

        # 3. Trashed / non-folder remote validation failure -> 400
        def bad_folder_handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/files/not-a-folder"):
                return httpx.Response(
                    200,
                    json={
                        "id": "not-a-folder",
                        "name": "doc.pdf",
                        "mimeType": "application/pdf",
                        "trashed": False,
                    },
                )
            return httpx.Response(200, json={"user": {"emailAddress": "ok@example.com"}})

        mock_client = httpx.Client(transport=httpx.MockTransport(bad_folder_handler))
        monkeypatch.setattr(
            "app.connectors.gdrive.GoogleDriveConnector._client",
            lambda self: (mock_client, False),
        )

        not_folder = client.post(
            "/api/v1/sources/gdrive",
            json={"name": "File Not Folder", "folder_id": "not-a-folder"},
        )
        assert not_folder.status_code == 400

        # 4. Duplicate registration -> 409
        first = client.post("/api/v1/sources/gdrive", json={"name": "Root 1"})
        assert first.status_code == 201
        dup = client.post("/api/v1/sources/gdrive", json={"name": "Root 2"})
        assert dup.status_code == 409

    def test_keyring_backend_roundtrip_and_corrupt_json(self, tmp_path, monkeypatch):
        vault: dict[tuple[str, str], str] = {}
        fake_keyring = types.ModuleType("keyring")

        def set_password(service: str, user: str, val: str) -> None:
            vault[(service, user)] = val

        def get_password(service: str, user: str) -> str | None:
            return vault.get((service, user))

        def delete_password(service: str, user: str) -> None:
            vault.pop((service, user), None)

        fake_keyring.set_password = set_password
        fake_keyring.get_password = get_password
        fake_keyring.delete_password = delete_password
        monkeypatch.setitem(sys.modules, "keyring", fake_keyring)

        store = TokenStore(secrets_dir=tmp_path / "secrets", backend="keyring")
        rec = TokenRecord(
            access_token="ya29.keyring-secret",  # noqa: S106
            refresh_token="1//keyring-refresh",  # noqa: S106
            account_email="kr@example.com",
        )
        store.save(rec)
        loaded = store.load()
        assert loaded is not None
        assert loaded.access_token == "ya29.keyring-secret"  # noqa: S105

        # Corrupted JSON in keyring raises TokenStorageCorruptError
        vault[("recoverx-gdrive", "gdrive_default")] = "{corrupted-json"
        with pytest.raises(TokenStorageCorruptError):
            store.load()

        store.delete()
        assert store.load() is None

    def test_aes_gcm_backend_when_cryptography_installed(self, tmp_path):
        pytest.importorskip("cryptography")
        secrets_dir = tmp_path / "secrets"
        store = TokenStore(secrets_dir=secrets_dir, backend="aes_gcm")
        rec = TokenRecord(
            access_token="ya29.aes-secret",  # noqa: S106
            refresh_token="1//aes-refresh",  # noqa: S106
            account_email="aes@example.com",
        )
        store.save(rec)
        loaded = store.load()
        assert loaded is not None
        assert loaded.access_token == "ya29.aes-secret"  # noqa: S105

        enc_file = secrets_dir / "gdrive_default.enc"
        assert b"ya29.aes-secret" not in enc_file.read_bytes()
        enc_file.write_bytes(b"corrupted-cipher")
        with pytest.raises(TokenStorageCorruptError):
            store.load()
