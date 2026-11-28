"""Upload finished downloads to an S3-compatible bucket.

The settings (endpoint, bucket, keys...) are entered in the UI and kept in
``s3_settings.json`` in the state dir. boto3 is imported lazily, so a
server that never uses s3 does not pay for loading it at startup.
"""

from __future__ import annotations

import logging
import os
import urllib.parse
from typing import Any

from state_store import AtomicJsonStore
from url_guard import validate_url

log = logging.getLogger('s3_storage')

_STRING_FIELDS = (
    'endpoint_url', 'region', 'bucket', 'access_key_id',
    'secret_access_key', 'prefix', 'public_url',
)
_URL_FIELDS = ('endpoint_url', 'public_url')
_DEFAULTS: dict[str, Any] = {**{name: '' for name in _STRING_FIELDS}}


def _check_http_url(name: str, value: str) -> None:
    """Empty is fine (unset), anything else must be an http(s) url."""
    if not value:
        return
    parts = urllib.parse.urlsplit(value)
    if parts.scheme not in ('http', 'https') or not parts.netloc:
        raise ValueError(f"'{name}' must be an http:// or https:// url")


class S3Storage:
    """Settings store plus uploader for one s3-compatible bucket."""

    def __init__(self, path: str):
        self._store = AtomicJsonStore(path, kind='s3_settings')
        self._settings = self._load()
        self._client = None

    def _load(self) -> dict[str, Any]:
        saved = self._store.load() or {}
        return {name: saved.get(name, default) for name, default in _DEFAULTS.items()}

    @property
    def is_configured(self) -> bool:
        s = self._settings
        return bool(s['bucket'] and s['access_key_id'] and s['secret_access_key'])

    def public_settings(self) -> dict[str, Any]:
        """What the UI may see: everything but the secret key."""
        shown = {k: v for k, v in self._settings.items() if k != 'secret_access_key'}
        shown['has_secret'] = bool(self._settings['secret_access_key'])
        shown['configured'] = self.is_configured
        return shown

    def update_settings(self, body: dict, allow_private: bool = False) -> dict[str, Any]:
        """Validate and save new settings; raises ValueError on bad input.

        a missing or empty secret_access_key keeps the stored one, so the UI
        never has to know it.
        """
        new = dict(self._settings)
        for name in _STRING_FIELDS:
            value = body.get(name, new[name] if name == 'secret_access_key' else '')
            if value is None:
                value = ''
            if not isinstance(value, str):
                raise ValueError(f"'{name}' must be a string")
            value = value.strip()
            if name == 'secret_access_key' and not value:
                value = self._settings['secret_access_key']
            new[name] = value
        for name in _URL_FIELDS:
            _check_http_url(name, new[name])
        # only the endpoint is ever connected to (public_url is just a link),
        # so it's the only one that needs the ssrf check. may do a dns lookup.
        if new['endpoint_url']:
            error = validate_url(new['endpoint_url'], allow_private=allow_private)
            if error:
                raise ValueError(f"'endpoint_url': {error}")

        self._store.save(new)
        self._restrict_file_permissions()
        self._settings = new
        self._client = None  # rebuilt with the new settings on next upload
        return self.public_settings()

    def _restrict_file_permissions(self) -> None:
        """The file holds the secret key, so keep it owner-only (best effort)."""
        try:
            os.chmod(self._store.path, 0o600)
        except OSError:
            pass

    def key_for(self, rel_name: str) -> str:
        """Object key: the prefix (if any) plus the relative path with forward slashes."""
        prefix = self._settings['prefix'].strip('/')
        key = rel_name.replace(os.sep, '/').lstrip('/')
        return f'{prefix}/{key}' if prefix else key

    def url_for(self, key: str) -> str:
        public_url = self._settings['public_url']
        if public_url:
            return f"{public_url.rstrip('/')}/{urllib.parse.quote(key)}"
        return f"s3://{self._settings['bucket']}/{key}"

    def _get_client(self):
        if self._client is None:
            import boto3
            from botocore.config import Config

            s = self._settings
            options: dict[str, Any] = {
                'aws_access_key_id': s['access_key_id'],
                'aws_secret_access_key': s['secret_access_key'],
                'config': Config(retries={'mode': 'standard'}),
            }
            if s['endpoint_url']:
                options['endpoint_url'] = s['endpoint_url']
            if s['region']:
                options['region_name'] = s['region']
            self._client = boto3.client('s3', **options)
        return self._client

    def upload_files(self, uploads: list[tuple[str, str]]) -> None:
        """Upload (local_path, key) pairs, blocking; raises on the first failure.

        upload_file handles multipart for big files by itself.
        """
        client = self._get_client()
        for local_path, key in uploads:
            client.upload_file(local_path, self._settings['bucket'], key)
