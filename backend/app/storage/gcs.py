"""ADC-based GCS adapter for the isolated synthetic photo plane."""
import asyncio
from app.storage.base import ObjectStorage, ObjectNotFoundError, ObjectStorageUnavailableError


class GoogleCloudObjectStorage(ObjectStorage):
    def __init__(self, *, project: str, bucket: str, client=None):
        # Import lazily: existing Railway image never needs the Google SDK.
        try:
            from google.cloud import storage
            self._client = client if client is not None else storage.Client(project=project)
            self._bucket = self._client.bucket(bucket)
        except Exception:
            raise ObjectStorageUnavailableError("Google storage client initialization failed") from None

    def _blob(self, key):
        if not isinstance(key, str) or not key.startswith("ephemeral-analysis/") or ".." in key.split("/"):
            raise ObjectStorageUnavailableError("invalid ephemeral object key")
        return self._bucket.blob(key)

    async def _run(self, fn, *args, **kwargs):
        from google.api_core.exceptions import NotFound
        # Drain any pending synchronous request on cancellation before the
        # caller may release an account-deletion or cleanup fence.
        task = asyncio.create_task(asyncio.to_thread(fn, *args, **kwargs))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            try:
                await task
            except Exception:
                pass
            raise
        except NotFound:
            raise ObjectNotFoundError("ephemeral object not found") from None
        except Exception:
            # Provider exception strings can contain URLs or object identities.
            raise ObjectStorageUnavailableError("Google storage operation failed") from None

    async def put(self, key, data, *, content_type=None):
        await self._run(self._blob(key).upload_from_string, data, content_type=content_type or "application/octet-stream",
                        if_generation_match=0, checksum="auto", timeout=20, retry=None)

    async def get(self, key):
        return await self._run(self._blob(key).download_as_bytes, checksum="auto", timeout=20, retry=None)

    async def delete(self, key):
        await self._run(self._blob(key).delete, timeout=20, retry=None)

    async def exists(self, key):
        try:
            return await self._run(self._blob(key).exists, timeout=20, retry=None)
        except ObjectNotFoundError:
            return False

    async def create_upload_authorization(self, key, *, content_type=None, expires_in_seconds=900):
        raise ObjectStorageUnavailableError("Direct uploads are disabled in the Google private plane")

    async def create_download_authorization(self, key, *, expires_in_seconds=900):
        raise ObjectStorageUnavailableError("Direct downloads are disabled in the Google private plane")
