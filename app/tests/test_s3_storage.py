"""Tests for s3 settings and the upload hook (no real network: the client is faked)."""

from __future__ import annotations

import json
import os
import stat
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web

import main
from download_options import DownloadOptions
from s3_storage import S3Storage
from test_download_queue import _make_download, dq_env  # noqa: F401  (dq_env is a fixture)
from ytdl import DownloadQueue, _download_info_from_record, _download_info_to_record

SETTINGS = {
    "endpoint_url": "https://s3.example.com",
    "region": "us-east-1",
    "bucket": "media",
    "access_key_id": "AKIA",
    "secret_access_key": "s3cret",
    "prefix": "/metube/",
    "public_url": "https://cdn.example.com/",
}


class FakeClient:
    """Stands in for the boto3 client; records uploads, can fail on demand."""

    def __init__(self, fail_on=None):
        self.uploaded = []
        self.fail_on = fail_on

    def upload_file(self, path, bucket, key):
        if key == self.fail_on:
            raise RuntimeError("boom")
        self.uploaded.append((path, bucket, key))


@pytest.fixture(autouse=True)
def no_dns(monkeypatch):
    # the endpoint check does a dns lookup, which tests must not depend on
    monkeypatch.setattr("s3_storage.validate_url", lambda url, allow_private=False: None)


@pytest.fixture
def s3(tmp_path):
    storage = S3Storage(str(tmp_path / "s3_settings.json"))
    storage.update_settings(SETTINGS)
    return storage


# settings

def test_settings_round_trip_across_instances(s3):
    again = S3Storage(s3._store.path)
    assert again.public_settings()["bucket"] == "media"
    assert again.is_configured


def test_secret_is_never_returned(s3):
    shown = s3.public_settings()
    assert "secret_access_key" not in shown
    assert shown["has_secret"] is True
    assert "s3cret" not in json.dumps(shown)


def test_empty_secret_keeps_the_old_one(s3):
    s3.update_settings({**SETTINGS, "secret_access_key": "", "bucket": "other"})
    assert s3._settings["secret_access_key"] == "s3cret"
    s3.update_settings({k: v for k, v in SETTINGS.items() if k != "secret_access_key"})
    assert s3._settings["secret_access_key"] == "s3cret"


def test_new_secret_replaces_the_old_one(s3):
    s3.update_settings({**SETTINGS, "secret_access_key": "  newer "})
    assert s3._settings["secret_access_key"] == "newer"


def test_settings_file_is_owner_only(s3):
    assert stat.S_IMODE(os.stat(s3._store.path).st_mode) == 0o600


def test_not_configured_without_bucket_or_keys(tmp_path):
    storage = S3Storage(str(tmp_path / "s3.json"))
    assert not storage.is_configured
    assert storage.public_settings()["configured"] is False
    storage.update_settings({**SETTINGS, "bucket": ""})
    assert not storage.is_configured


@pytest.mark.parametrize("field", ["endpoint_url", "public_url"])
@pytest.mark.parametrize("bad", ["ftp://x", "s3.example.com:9000", "http://"])
def test_urls_must_be_http(s3, field, bad):
    with pytest.raises(ValueError, match=field):
        s3.update_settings({**SETTINGS, field: bad})


def test_rejects_non_string_and_non_bool(s3):
    with pytest.raises(ValueError, match="bucket"):
        s3.update_settings({**SETTINGS, "bucket": 5})


def test_failed_validation_keeps_the_saved_settings(s3):
    with pytest.raises(ValueError):
        s3.update_settings({**SETTINGS, "bucket": "changed", "endpoint_url": "nope"})
    assert s3.public_settings()["bucket"] == "media"


def test_settings_change_drops_the_cached_client(s3):
    s3._client = FakeClient()
    s3.update_settings({**SETTINGS, "bucket": "other"})
    assert s3._client is None


# keys and urls

def test_key_has_normalized_prefix_and_forward_slashes(s3):
    assert s3.key_for("Folder/video.mp4") == "metube/Folder/video.mp4"
    s3.update_settings({**SETTINGS, "prefix": ""})
    assert s3.key_for("video.mp4") == "video.mp4"


def test_url_uses_public_url_and_quotes_the_key(s3):
    assert s3.url_for("metube/my video.mp4") == "https://cdn.example.com/metube/my%20video.mp4"


def test_url_falls_back_to_s3_scheme(s3):
    s3.update_settings({**SETTINGS, "public_url": ""})
    assert s3.url_for("metube/a.mp4") == "s3://media/metube/a.mp4"


# routes

@pytest.fixture
def s3_routes(s3, monkeypatch):
    monkeypatch.setattr(main, "dqueue", MagicMock(s3=s3))
    monkeypatch.setattr(main.config, "ALLOW_S3_SETTINGS", True)
    monkeypatch.setattr(main.config, "ALLOW_PRIVATE_ADDRESSES", False)
    return s3


def _post(body):
    req = MagicMock(spec=web.Request)
    req.json = AsyncMock(return_value=body)
    return req


@pytest.mark.asyncio
async def test_settings_routes(s3_routes):
    got = json.loads((await main.s3_settings_get(MagicMock())).text)
    assert got["enabled"] is True and got["bucket"] == "media"
    assert "secret_access_key" not in got and "delete_local" not in got

    saved = json.loads((await main.s3_settings_update(_post({**SETTINGS, "bucket": "new", "secret_access_key": ""}))).text)
    assert saved["bucket"] == "new" and saved["has_secret"] is True and saved["enabled"] is True

    bad = await main.s3_settings_update(_post({**SETTINGS, "public_url": "nope"}))
    assert bad.status == 400 and "public_url" in json.loads(bad.text)["error"]


@pytest.mark.asyncio
async def test_settings_routes_are_closed_when_disabled(s3_routes, monkeypatch):
    monkeypatch.setattr(main.config, "ALLOW_S3_SETTINGS", False)
    got = await main.s3_settings_get(MagicMock())
    assert json.loads(got.text) == {"enabled": False}
    denied = await main.s3_settings_update(_post({**SETTINGS, "bucket": "hacked"}))
    assert denied.status == 403
    assert json.loads(denied.text)["error"] == "S3 settings are disabled (ALLOW_S3_SETTINGS)"
    assert s3_routes.public_settings()["bucket"] == "media"


@pytest.mark.asyncio
async def test_private_endpoint_is_refused_unless_allowed(s3_routes, monkeypatch):
    monkeypatch.undo()  # back to the real validate_url
    monkeypatch.setattr(main, "dqueue", MagicMock(s3=s3_routes))
    monkeypatch.setattr(main.config, "ALLOW_S3_SETTINGS", True)
    body = {**SETTINGS, "endpoint_url": "http://127.0.0.1:9000"}

    monkeypatch.setattr(main.config, "ALLOW_PRIVATE_ADDRESSES", False)
    refused = await main.s3_settings_update(_post(body))
    assert refused.status == 400 and "endpoint_url" in json.loads(refused.text)["error"]

    monkeypatch.setattr(main.config, "ALLOW_PRIVATE_ADDRESSES", True)
    allowed = await main.s3_settings_update(_post(body))
    assert allowed.status == 200


def test_old_settings_file_with_delete_local_still_loads(tmp_path):
    path = tmp_path / "s3_settings.json"
    path.write_text(json.dumps({"schema_version": 2, "kind": "s3_settings", **SETTINGS, "delete_local": True}))
    storage = S3Storage(str(path))
    assert storage.is_configured
    assert "delete_local" not in storage.public_settings()


def test_parse_download_options_reads_upload_to_s3():
    body = {"url": "https://example.com/v", "download_type": "video", "quality": "best", "format": "any"}
    assert main.parse_download_options(body)[1].upload_to_s3 is False
    assert main.parse_download_options({**body, "upload_to_s3": True})[1].upload_to_s3 is True


def test_parse_download_options_reads_s3_delete_local():
    body = {"url": "https://example.com/v", "download_type": "video", "quality": "best", "format": "any"}
    assert main.parse_download_options(body)[1].s3_delete_local is False
    assert main.parse_download_options({**body, "s3_delete_local": True})[1].s3_delete_local is True


# the upload hook

def _finished_download(dq_env, files=("video.mp4",)):
    download = _make_download(dq_env, status="finished", filename=files[0])
    download.info.upload_to_s3 = True
    for name in files:
        with open(os.path.join(dq_env.DOWNLOAD_DIR, name), "wb") as f:
            f.write(b"data")
    return download


async def _finish(dq, download):
    """What __start_download does once yt-dlp is done."""
    await dq._upload_to_s3_if_requested(download)
    await dq._post_download_cleanup(download)


def _queue_with_s3(dq_env, s3, client):
    dq_env.ALLOW_S3_SETTINGS = True
    dq = DownloadQueue(dq_env, AsyncMock())
    dq.s3 = s3
    s3._client = client
    return dq


@pytest.mark.asyncio
async def test_upload_sets_key_and_url_and_keeps_files(dq_env, s3):
    client = FakeClient()
    dq = _queue_with_s3(dq_env, s3, client)
    download = _finished_download(dq_env, ("video.mp4", "chap.mp4", "en.srt"))
    download.info.chapter_files = [{"filename": "chap.mp4", "size": 1}]
    download.info.subtitle_files = [{"filename": "en.srt", "size": 1}]

    await _finish(dq, download)

    info = download.info
    assert [key for _, _, key in client.uploaded] == ["metube/video.mp4", "metube/chap.mp4", "metube/en.srt"]
    assert info.status == "finished"
    assert info.s3_key == "metube/video.mp4"
    assert info.s3_url == "https://cdn.example.com/metube/video.mp4"
    assert info.s3_error is None and info.msg is None
    assert os.path.exists(os.path.join(dq_env.DOWNLOAD_DIR, "video.mp4"))


@pytest.mark.asyncio
async def test_upload_failure_is_recorded_not_raised(dq_env, s3):
    dq = _queue_with_s3(dq_env, s3, FakeClient(fail_on="metube/video.mp4"))
    download = _finished_download(dq_env)

    await _finish(dq, download)

    assert download.info.status == "finished"
    assert download.info.s3_error == "boom"
    assert download.info.s3_url is None
    assert os.path.exists(os.path.join(dq_env.DOWNLOAD_DIR, "video.mp4"))


@pytest.mark.asyncio
async def test_s3_delete_local_removes_files_after_success(dq_env, s3):
    dq = _queue_with_s3(dq_env, s3, FakeClient())
    download = _finished_download(dq_env)
    download.info.s3_delete_local = True

    await _finish(dq, download)

    assert not os.path.exists(os.path.join(dq_env.DOWNLOAD_DIR, "video.mp4"))
    assert download.info.s3_error is None
    assert download.info.s3_local_removed is True


@pytest.mark.asyncio
async def test_s3_delete_local_keeps_files_when_any_upload_fails(dq_env, s3):
    dq = _queue_with_s3(dq_env, s3, FakeClient(fail_on="metube/chap.mp4"))
    download = _finished_download(dq_env, ("video.mp4", "chap.mp4"))
    download.info.s3_delete_local = True
    download.info.chapter_files = [{"filename": "chap.mp4", "size": 1}]

    await _finish(dq, download)

    assert download.info.s3_error == "boom"
    assert download.info.s3_local_removed is False
    assert os.path.exists(os.path.join(dq_env.DOWNLOAD_DIR, "video.mp4"))
    assert os.path.exists(os.path.join(dq_env.DOWNLOAD_DIR, "chap.mp4"))


@pytest.mark.asyncio
async def test_files_stay_without_s3_delete_local(dq_env, s3):
    dq = _queue_with_s3(dq_env, s3, FakeClient())
    download = _finished_download(dq_env)
    await _finish(dq, download)
    assert download.info.s3_local_removed is False
    assert os.path.exists(os.path.join(dq_env.DOWNLOAD_DIR, "video.mp4"))


@pytest.mark.asyncio
async def test_disabled_gate_skips_the_upload(dq_env, s3):
    client = FakeClient()
    dq = _queue_with_s3(dq_env, s3, client)
    dq_env.ALLOW_S3_SETTINGS = False
    download = _finished_download(dq_env)
    await _finish(dq, download)
    assert client.uploaded == []
    assert download.info.status == "finished"
    assert download.info.s3_error == "S3 uploads are disabled"


@pytest.mark.asyncio
async def test_upload_runs_after_the_download_slot_is_released(dq_env, s3):
    dq_env.MAX_CONCURRENT_DOWNLOADS = 1
    dq = _queue_with_s3(dq_env, s3, FakeClient())
    download = _finished_download(dq_env)
    slot_free_during_upload = []

    def upload_files(uploads):
        slot_free_during_upload.append(not dq.semaphore.locked())

    s3.upload_files = upload_files
    download.start = AsyncMock()  # yt-dlp is "done": the file and status are already set up
    await dq._DownloadQueue__start_download(download)

    assert slot_free_during_upload == [True]
    assert not dq.semaphore.locked()


@pytest.mark.asyncio
async def test_not_configured_sets_error_and_finishes(dq_env, tmp_path):
    dq_env.ALLOW_S3_SETTINGS = True
    dq = DownloadQueue(dq_env, AsyncMock())
    download = _finished_download(dq_env)

    await _finish(dq, download)

    assert download.info.status == "finished"
    assert download.info.s3_error == "S3 is not configured"


@pytest.mark.asyncio
async def test_no_upload_unless_asked_or_finished(dq_env, s3):
    client = FakeClient()
    dq = _queue_with_s3(dq_env, s3, client)
    download = _finished_download(dq_env)
    download.info.upload_to_s3 = False
    await _finish(dq, download)
    failed = _finished_download(dq_env)
    failed.info.status = "downloading"
    await _finish(dq, failed)
    assert client.uploaded == []


@pytest.mark.asyncio
async def test_path_escaping_the_download_dir_is_not_uploaded(dq_env, s3):
    client = FakeClient()
    dq = _queue_with_s3(dq_env, s3, client)
    download = _finished_download(dq_env)
    download.info.chapter_files = [{"filename": "../outside.mp4", "size": 1}]

    await _finish(dq, download)

    assert client.uploaded == []
    assert "outside the download directory" in download.info.s3_error


# persistence and old records

def test_s3_fields_survive_a_persisted_record(dq_env):
    info = _make_download(dq_env, status="finished", filename="v.mp4").info
    info.upload_to_s3, info.s3_key, info.s3_url = True, "k/v.mp4", "s3://b/k/v.mp4"
    restored = _download_info_from_record(_download_info_to_record(info, include_entry=False))
    assert (restored.upload_to_s3, restored.s3_key, restored.s3_url) == (True, "k/v.mp4", "s3://b/k/v.mp4")


def test_old_records_load_with_s3_defaults():
    info = _download_info_from_record({"id": "i", "title": "t", "url": "u", "quality": "best", "format": "any"})
    assert (info.upload_to_s3, info.s3_key, info.s3_url, info.s3_error) == (False, None, None, None)


def test_options_carry_upload_to_s3_into_download_info():
    from ytdl import DownloadInfo
    fields = DownloadOptions(upload_to_s3=True).download_info_fields()
    info = DownloadInfo(id="i", title="t", url="u", error=None, entry=None, **fields)
    assert info.upload_to_s3 is True


def test_s3_delete_local_survives_a_persisted_record(dq_env):
    info = _make_download(dq_env, status="finished", filename="v.mp4").info
    info.s3_delete_local = info.s3_local_removed = True
    restored = _download_info_from_record(_download_info_to_record(info, include_entry=False))
    assert (restored.s3_delete_local, restored.s3_local_removed) == (True, True)


def test_old_records_load_without_s3_delete_local():
    info = _download_info_from_record({"id": "i", "title": "t", "url": "u", "quality": "best", "format": "any"})
    assert (info.s3_delete_local, info.s3_local_removed) == (False, False)


def test_subscription_carries_the_s3_flags():
    from subscriptions import SubscriptionInfo, _subscription_to_record
    sub = SubscriptionInfo(id="s", name="n", url="https://example.com/c", upload_to_s3=True, s3_delete_local=True)
    options = sub.download_options()
    assert (options.upload_to_s3, options.s3_delete_local) == (True, True)
    public = sub.to_public_dict()
    assert (public["upload_to_s3"], public["s3_delete_local"]) == (True, True)
    assert _subscription_to_record(sub)["s3_delete_local"] is True
