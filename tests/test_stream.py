"""Tests for the finite-file HTTP streaming server."""

from __future__ import annotations

import asyncio
import importlib
import os
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

ROOT = Path(__file__).resolve().parents[1]
CUSTOM_COMPONENTS = ROOT / "custom_components"
INTEGRATION = CUSTOM_COMPONENTS / "lg_musicflow"

custom_components = sys.modules.setdefault(
    "custom_components", types.ModuleType("custom_components")
)
custom_components.__path__ = [str(CUSTOM_COMPONENTS)]
lg_musicflow = sys.modules.setdefault(
    "custom_components.lg_musicflow", types.ModuleType("custom_components.lg_musicflow")
)
lg_musicflow.__path__ = [str(INTEGRATION)]

homeassistant = types.ModuleType("homeassistant")
homeassistant.__path__ = []
homeassistant_core = types.ModuleType("homeassistant.core")
homeassistant_core.HomeAssistant = object
homeassistant_helpers = types.ModuleType("homeassistant.helpers")
homeassistant_helpers.__path__ = []
homeassistant_aiohttp = types.ModuleType("homeassistant.helpers.aiohttp_client")
homeassistant_aiohttp.async_get_clientsession = lambda hass: None
sys.modules.setdefault("homeassistant", homeassistant)
sys.modules.setdefault("homeassistant.core", homeassistant_core)
sys.modules.setdefault("homeassistant.helpers", homeassistant_helpers)
sys.modules.setdefault("homeassistant.helpers.aiohttp_client", homeassistant_aiohttp)

stream_module = importlib.import_module("custom_components.lg_musicflow.stream")
LGMusicFlowStreamManager = stream_module.LGMusicFlowStreamManager
PreparedStream = stream_module.PreparedStream
finite_stream_url = stream_module.finite_stream_url


class StreamUrlTests(unittest.TestCase):
    """Verify Music Assistant flow URLs resolve to the same finite queue item."""

    def test_rewrites_only_flow_path_segment(self) -> None:
        flow_url = (
            "http://10.0.2.52:8097/flow/session/queue/item/"
            "media_player.darkbar.mp3?token=abc"
        )
        self.assertEqual(
            finite_stream_url(flow_url),
            "http://10.0.2.52:8097/single/session/queue/item/"
            "media_player.darkbar.mp3?token=abc",
        )

    def test_preserves_non_flow_url(self) -> None:
        url = "http://10.0.2.52:8123/local/test.mp3"
        self.assertEqual(finite_stream_url(url), url)


class FakeHass:
    """Minimal executor surface used by the stream manager."""

    async def async_add_executor_job(self, target, *args):
        """Run blocking work off the event loop."""
        return await asyncio.to_thread(target, *args)


class StreamServerTests(unittest.IsolatedAsyncioTestCase):
    """Verify exact HEAD and byte-range responses."""

    async def asyncSetUp(self) -> None:
        descriptor, raw_path = tempfile.mkstemp(prefix="lg-musicflow-test-")
        self.path = Path(raw_path)
        os.close(descriptor)
        await asyncio.to_thread(self.path.write_bytes, b"0123456789abcdef")

        self.manager = LGMusicFlowStreamManager(FakeHass(), port=0)
        await self.manager.async_start()
        self.addAsyncCleanup(self.manager.async_stop)
        self.object_id = "123456789"
        self.manager._entries[self.object_id] = PreparedStream(
            object_id=self.object_id,
            url="unused",
            path=self.path,
            upstream_url=None,
            content_type="audio/mpeg",
            size=16,
            allowed_host="127.0.0.1",
            expires_at=time.monotonic() + 60,
        )
        self.port = self.manager._server.sockets[0].getsockname()[1]
        self.media_path = f"/audio-item-{self.manager.server_uuid}-{self.object_id}"

    async def _request(
        self, request: bytes, body_size: int = 0
    ) -> tuple[list[str], bytes]:
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        writer.write(request)
        await writer.drain()
        raw_headers = await reader.readuntil(b"\r\n\r\n")
        body = await reader.readexactly(body_size) if body_size else b""
        writer.close()
        await writer.wait_closed()
        return raw_headers.decode("latin-1").split("\r\n")[:-2], body

    async def test_head_matches_expected_response(self) -> None:
        headers, body = await self._request(
            (
                f"HEAD {self.media_path} HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.port}\r\n"
                "Accept: */*\r\n\r\n"
            ).encode("ascii")
        )

        self.assertEqual(
            headers,
            [
                "HTTP/1.1 200 OK",
                "Connection: Keep-Alive",
                "Content-Type: audio/mpeg",
                "Accept-Ranges: bytes",
                "Content-Length: 16",
            ],
        )
        self.assertEqual(body, b"")

    async def test_get_serves_exact_byte_range(self) -> None:
        headers, body = await self._request(
            (
                f"GET {self.media_path} HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.port}\r\n"
                "Range: bytes=2-5\r\n"
                "getcontentFeatures.dlna.org: 1\r\n"
                "transferMode.dlna.org: Streaming\r\n\r\n"
            ).encode("ascii"),
            body_size=4,
        )

        self.assertEqual(
            headers,
            [
                "HTTP/1.1 206 Partial Content",
                "Connection: Keep-Alive",
                "Content-Type: audio/mpeg",
                "Content-Range: bytes 2-5/16",
                "Content-Length: 4",
                "Accept-Ranges: bytes",
            ],
        )
        self.assertEqual(body, b"2345")

    async def test_music_assistant_flow_registers_as_finite_mp3(self) -> None:
        prepared = await self.manager.async_prepare(
            "http://127.0.0.1:8097/flow/session/queue/item/player.mp3",
            allowed_host="127.0.0.1",
            duration=10,
        )

        self.assertIsNone(prepared.path)
        self.assertTrue(prepared.is_flow)
        self.assertEqual(
            prepared.upstream_url,
            "http://127.0.0.1:8097/flow/session/queue/item/player.mp3",
        )
        self.assertEqual(
            prepared.probe_url,
            "http://127.0.0.1:8097/single/session/queue/item/player.mp3",
        )
        self.assertEqual(prepared.content_type, "audio/mpeg")
        self.assertEqual(prepared.size, stream_module.FLOW_STREAM_BYTES)

    async def test_music_assistant_flow_with_zero_duration_uses_fallback_size(self) -> None:
        prepared = await self.manager.async_prepare(
            "http://127.0.0.1:8097/single/session/ugp_tjjfpyas/item/player.mp3",
            allowed_host="127.0.0.1",
            duration=0,
        )

        self.assertIsNone(prepared.path)
        self.assertFalse(prepared.is_flow)
        self.assertEqual(
            prepared.upstream_url,
            "http://127.0.0.1:8097/single/session/ugp_tjjfpyas/item/player.mp3",
        )
        self.assertEqual(prepared.content_type, "audio/mpeg")
        self.assertEqual(
            prepared.size,
            stream_module.DEFAULT_MA_STREAM_DURATION_SECONDS
            * stream_module.MP3_BYTES_PER_SECOND,
        )

    async def test_flow_probe_uses_probe_url_and_playback_uses_flow_url(self) -> None:
        class FakeWriter:
            def __init__(self) -> None:
                self.body = bytearray()

            def write(self, data: bytes) -> None:
                self.body.extend(data)

            async def drain(self) -> None:
                return None

        entry = PreparedStream(
            object_id="987654321",
            url="unused",
            path=None,
            upstream_url="http://unused/flow/item.mp3",
            content_type="audio/mpeg",
            size=stream_module.FLOW_STREAM_BYTES,
            allowed_host="127.0.0.1",
            expires_at=time.monotonic() + 60,
            probe_url="http://unused/single/item.mp3",
            is_flow=True,
        )
        writer = FakeWriter()
        mock_send = AsyncMock()
        self.manager._async_send_upstream_range = mock_send

        await self.manager._async_send_file(
            writer,
            entry,
            start=0,
            end=65535,
            partial=True,
        )
        mock_send.assert_awaited_once_with(
            writer,
            "http://unused/single/item.mp3",
            0,
            65536,
            warn_if_short=False,
        )

        mock_send.reset_mock()
        await self.manager._async_send_file(
            writer,
            entry,
            start=0,
            end=524287,
            partial=True,
        )
        mock_send.assert_awaited_once_with(
            writer,
            "http://unused/flow/item.mp3",
            0,
            524288,
            warn_if_short=False,
        )

    async def test_music_assistant_ugp_registers_as_finite_mp3(self) -> None:
        prepared = await self.manager.async_prepare(
            "http://127.0.0.1:8097/ugp/ugp_tjjfpyas.mp3?player_id=media_player.darkbar",
            allowed_host="127.0.0.1",
            duration=0,
        )

        self.assertIsNone(prepared.path)
        self.assertEqual(
            prepared.upstream_url,
            "http://127.0.0.1:8097/ugp/ugp_tjjfpyas.mp3?player_id=media_player.darkbar",
        )
        self.assertEqual(prepared.content_type, "audio/mpeg")
        self.assertEqual(
            prepared.size,
            stream_module.DEFAULT_MA_STREAM_DURATION_SECONDS
            * stream_module.MP3_BYTES_PER_SECOND,
        )

    async def test_upstream_range_discards_prefix_and_limits_output(self) -> None:
        class FakeContent:
            async def iter_chunked(self, chunk_size):
                del chunk_size
                for chunk in (b"012", b"345", b"6789"):
                    yield chunk

        class FakeResponse:
            status = 200
            content = FakeContent()

            def close(self):
                return None

        class FakeSession:
            async def get(self, url, **kwargs):
                del url, kwargs
                return FakeResponse()

        class FakeWriter:
            def __init__(self):
                self.body = bytearray()

            def write(self, data):
                self.body.extend(data)

            async def drain(self):
                return None

        original_get_session = stream_module.async_get_clientsession
        stream_module.async_get_clientsession = lambda hass: FakeSession()
        self.addCleanup(
            setattr,
            stream_module,
            "async_get_clientsession",
            original_get_session,
        )
        writer = FakeWriter()

        await self.manager._async_send_upstream_range(
            writer,
            "http://unused/single/item.mp3",
            start=2,
            length=4,
        )

        self.assertEqual(bytes(writer.body), b"2345")

    async def test_id3v1_probe_does_not_render_entire_upstream(self) -> None:
        """The SJ9's ID3v1 probe is answered without traversing a live stream."""

        class FakeWriter:
            def __init__(self):
                self.body = bytearray()

            def write(self, data):
                self.body.extend(data)

            async def drain(self):
                return None

        entry = PreparedStream(
            object_id="987654321",
            url="unused",
            path=None,
            upstream_url="http://unused/single/item.mp3",
            content_type="audio/mpeg",
            size=400_000,
            allowed_host="127.0.0.1",
            expires_at=time.monotonic() + 60,
        )
        writer = FakeWriter()
        self.manager._async_send_upstream_range = AsyncMock()

        await self.manager._async_send_file(
            writer,
            entry,
            start=399_872,
            end=399_999,
            partial=True,
        )

        _, body = bytes(writer.body).split(b"\r\n\r\n", 1)
        self.assertEqual(body, bytes(128))
        self.manager._async_send_upstream_range.assert_not_awaited()

    async def test_prepare_downloads_and_creates_temp_file(self) -> None:
        """Verify non-MA HTTP media downloads to a temp file created via _create_temp_file."""

        class FakeContent:
            async def iter_chunked(self, chunk_size):
                del chunk_size
                yield b"audio-bytes"

        class FakeResponse:
            status = 200
            content_length = 11
            headers = {"Content-Type": "audio/mpeg"}
            content = FakeContent()

            def release(self):
                return None

        class FakeSession:
            async def get(self, url, **kwargs):
                del url, kwargs
                return FakeResponse()

        original_get_session = stream_module.async_get_clientsession
        stream_module.async_get_clientsession = lambda hass: FakeSession()
        self.addCleanup(
            setattr,
            stream_module,
            "async_get_clientsession",
            original_get_session,
        )

        prepared = await self.manager.async_prepare(
            "http://127.0.0.1:8123/local/sample.mp3",
            allowed_host="127.0.0.1",
        )
        self.assertIsNotNone(prepared.path)
        self.assertEqual(prepared.path.read_bytes(), b"audio-bytes")
        self.assertEqual(prepared.size, 11)
        self.assertEqual(prepared.content_type, "audio/mpeg")

    async def test_prepare_registers_live_stream_without_content_length(self) -> None:
        """Endless upstream with no Content-Length registers as live with cached prefix."""
        chunk_size = 40 * 1024
        first_chunk = b"A" * chunk_size
        second_chunk = b"B" * chunk_size
        response_closed = False
        response_released = False

        class FakeContent:
            def __init__(self) -> None:
                self._chunks = [first_chunk, second_chunk]

            async def readany(self) -> bytes:
                return self._chunks.pop(0) if self._chunks else b""

        class FakeResponse:
            status = 200
            content_length = None
            headers = {"Content-Type": "audio/mpeg; charset=utf-8"}
            content = FakeContent()

            def close(self) -> None:
                nonlocal response_closed
                response_closed = True

            def release(self) -> None:
                nonlocal response_released
                response_released = True

        class FakeSession:
            async def get(self, url, **kwargs):
                del url, kwargs
                return FakeResponse()

        original_get_session = stream_module.async_get_clientsession
        stream_module.async_get_clientsession = lambda hass: FakeSession()
        self.addCleanup(
            setattr,
            stream_module,
            "async_get_clientsession",
            original_get_session,
        )

        prepared = await self.manager.async_prepare(
            "http://127.0.0.1:8097/source/spotify/player/item.mp3",
            allowed_host="127.0.0.1",
        )
        self.assertTrue(prepared.is_live)
        self.assertTrue(prepared.is_flow)
        self.assertEqual(prepared.size, stream_module.FLOW_STREAM_BYTES)
        self.assertEqual(prepared.content_type, "audio/mpeg")
        self.assertEqual(len(prepared.live_prefix), stream_module.LIVE_PREFIX_BYTES)
        self.assertTrue(response_closed)
        self.assertFalse(response_released)

    async def test_prepare_chunked_finite_stream_falls_back_to_disk_cache(self) -> None:
        """Small chunked response ending within prefix takes disk-cache path."""

        class FakeContent:
            def __init__(self) -> None:
                self._sent = False

            async def readany(self) -> bytes:
                if not self._sent:
                    self._sent = True
                    return b"0123456789abcdef"
                return b""

            async def iter_chunked(self, chunk_size):
                del chunk_size
                if False:
                    yield b""

        class FakeResponse:
            status = 200
            content_length = None
            headers = {"Content-Type": "audio/mpeg"}
            content = FakeContent()

            def release(self) -> None:
                return None

        class FakeSession:
            async def get(self, url, **kwargs):
                del url, kwargs
                return FakeResponse()

        original_get_session = stream_module.async_get_clientsession
        stream_module.async_get_clientsession = lambda hass: FakeSession()
        self.addCleanup(
            setattr,
            stream_module,
            "async_get_clientsession",
            original_get_session,
        )

        prepared = await self.manager.async_prepare(
            "http://127.0.0.1:8123/local/chunked.mp3",
            allowed_host="127.0.0.1",
        )
        self.assertFalse(prepared.is_live)
        self.assertIsNotNone(prepared.path)
        self.assertEqual(prepared.path.read_bytes(), b"0123456789abcdef")
        self.assertEqual(prepared.size, 16)

    async def test_live_stream_probe_uses_prefix_and_playback_starts_at_zero(
        self,
    ) -> None:
        """Live stream serves startup probes from live_prefix and streams live from offset 0."""

        class FakeWriter:
            def __init__(self) -> None:
                self.body = bytearray()

            def write(self, data: bytes) -> None:
                self.body.extend(data)

            async def drain(self) -> None:
                return None

        prefix = b"P" * 1024
        entry = PreparedStream(
            object_id="987654321",
            url="unused",
            path=None,
            upstream_url="http://unused/source/spotify/live.mp3",
            content_type="audio/mpeg",
            size=stream_module.FLOW_STREAM_BYTES,
            allowed_host="127.0.0.1",
            expires_at=time.monotonic() + 60,
            is_flow=True,
            is_live=True,
            live_prefix=prefix,
        )
        writer = FakeWriter()
        mock_send = AsyncMock()
        self.manager._async_send_upstream_range = mock_send

        await self.manager._async_send_file(
            writer,
            entry,
            start=0,
            end=511,
            partial=True,
        )
        _, body = bytes(writer.body).split(b"\r\n\r\n", 1)
        self.assertEqual(body, prefix[:512])
        mock_send.assert_not_awaited()

        writer.body.clear()
        await self.manager._async_send_file(
            writer,
            entry,
            start=44,
            end=4095,
            partial=True,
        )
        mock_send.assert_awaited_once_with(
            writer,
            "http://unused/source/spotify/live.mp3",
            0,
            4052,
            warn_if_short=False,
        )


if __name__ == "__main__":
    unittest.main()
