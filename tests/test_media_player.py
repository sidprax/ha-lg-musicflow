"""Tests for LG Music Flow media player platform."""

from __future__ import annotations

import sys
import types
from typing import Generic, TypeVar
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CUSTOM_COMPONENTS = ROOT / "custom_components"
INTEGRATION = CUSTOM_COMPONENTS / "lg_musicflow"

custom_components = sys.modules.setdefault(
    "custom_components", types.ModuleType("custom_components")
)
custom_components.__path__ = [str(CUSTOM_COMPONENTS)]

homeassistant = sys.modules.setdefault(
    "homeassistant", types.ModuleType("homeassistant")
)
homeassistant.__path__ = []

components_mod = sys.modules.setdefault(
    "homeassistant.components", types.ModuleType("homeassistant.components")
)
components_mod.__path__ = []

media_player_mod = types.ModuleType("homeassistant.components.media_player")


class MediaPlayerDeviceClass:
    SPEAKER = "speaker"


class MediaPlayerState:
    PLAYING = "playing"
    PAUSED = "paused"
    BUFFERING = "buffering"
    ON = "on"
    OFF = "off"
    IDLE = "idle"
    STANDBY = "standby"


class MediaPlayerEntityFeature:
    VOLUME_SET = 1
    VOLUME_MUTE = 2
    VOLUME_STEP = 4
    SELECT_SOURCE = 8
    SELECT_SOUND_MODE = 16
    PLAY_MEDIA = 32
    PLAY = 64
    PAUSE = 128
    STOP = 256
    MEDIA_ANNOUNCE = 512
    BROWSE_MEDIA = 1024
    TURN_OFF = 2048
    TURN_ON = 4096
    GROUPING = 8192


media_player_mod.MediaPlayerDeviceClass = MediaPlayerDeviceClass
media_player_mod.MediaPlayerState = MediaPlayerState
media_player_mod.MediaPlayerEntityFeature = MediaPlayerEntityFeature
media_player_mod.MediaPlayerEntity = object
media_player_mod.MediaType = object
media_player_mod.async_process_play_media_url = lambda hass, url: url
sys.modules["homeassistant.components.media_player"] = media_player_mod

media_source_mod = types.ModuleType("homeassistant.components.media_source")
media_source_mod.is_media_source_id = lambda media_id: False
sys.modules["homeassistant.components.media_source"] = media_source_mod

exceptions_mod = sys.modules.setdefault(
    "homeassistant.exceptions", types.ModuleType("homeassistant.exceptions")
)
exceptions_mod.HomeAssistantError = Exception

helpers_mod = sys.modules.setdefault(
    "homeassistant.helpers", types.ModuleType("homeassistant.helpers")
)
helpers_mod.__path__ = []

device_reg_mod = types.ModuleType("homeassistant.helpers.device_registry")
device_reg_mod.DeviceInfo = dict
sys.modules["homeassistant.helpers.device_registry"] = device_reg_mod

entity_plat_mod = types.ModuleType("homeassistant.helpers.entity_platform")
entity_plat_mod.AddEntitiesCallback = object
sys.modules["homeassistant.helpers.entity_platform"] = entity_plat_mod

update_coord_mod = sys.modules.setdefault(
    "homeassistant.helpers.update_coordinator",
    types.ModuleType("homeassistant.helpers.update_coordinator"),
)

_T = TypeVar("_T")


class CoordinatorEntity(Generic[_T]):
    def __init__(self, coordinator: _T) -> None:
        self.coordinator = coordinator

    async def async_added_to_hass(self) -> None:
        pass

    async def async_will_remove_from_hass(self) -> None:
        pass


update_coord_mod.CoordinatorEntity = CoordinatorEntity

core_mod = sys.modules.setdefault(
    "homeassistant.core", types.ModuleType("homeassistant.core")
)
core_mod.HomeAssistant = object

const_mod = sys.modules.setdefault(
    "homeassistant.const", types.ModuleType("homeassistant.const")
)
const_mod.CONF_HOST = "host"
const_mod.CONF_NAME = "name"

from custom_components.lg_musicflow.client import LGMusicFlowError
from custom_components.lg_musicflow.const import (
    DATA_MEDIA_PLAYERS,
    DATA_STREAM_MANAGER,
    DOMAIN,
    SPK_TYPE_MASTER,
    SPK_TYPE_SLAVE,
    SPK_TYPE_STANDALONE,
    STATE_PLAYING,
)
from custom_components.lg_musicflow.media_player import LGMusicFlowMediaPlayer


class FakeClient:
    def __init__(self, host: str = "10.0.2.154") -> None:
        self.host = host
        self.media_stop_called = False
        self.function_set: int | None = None
        self.sound_mode_set: int | None = None
        self.closed = False
        self.commands: list[tuple[str, Any]] = []

    async def async_set_function(self, fn: int) -> None:
        self.function_set = fn

    async def async_set_sound_mode(self, mode: int) -> None:
        self.sound_mode_set = mode

    async def async_media_stop(self) -> None:
        self.media_stop_called = True

    async def async_set_group(self, grinfo: str, *, is_all_wired: bool = False) -> None:
        self.commands.append(("GROUP_SET", grinfo))

    async def async_destroy_group(self) -> None:
        self.commands.append(("GROUP_DESTROY", None))

    async def async_close(self) -> None:
        self.closed = True


class FakeCoordinator:
    def __init__(
        self,
        data: dict | None = None,
        *,
        host: str = "10.0.2.154",
        product_info: dict | None = None,
        hass: types.SimpleNamespace | None = None,
    ) -> None:
        self.data = data or {}
        self.product_info = product_info or {
            "modelname": "SJ9",
            "info": {
                "wirelessmac": "00:11:22:33:44:55",
                "functionlist": [0, 4, 7],
                "eqlist": [0, 7, 13, 14, 15],
            },
        }
        self.client = FakeClient(host=host)
        self.hass = hass or types.SimpleNamespace(
            data={DOMAIN: {DATA_STREAM_MANAGER: FakeStreamManager()}}
        )
        self.refreshed = False
        self.product_info_refreshed = False
        self.next_product_info: dict | None = None
        self.pause_standby = True
        self.update_interval = None

    async def async_request_refresh(self) -> None:
        self.refreshed = True

    async def async_refresh_product_info(self) -> dict:
        self.product_info_refreshed = True
        if self.next_product_info is not None:
            self.product_info = self.next_product_info
        return self.product_info


class FakeStreamManager:
    async def async_release(self, stream_id: str | None) -> None:
        pass


class MediaPlayerStateTests(unittest.IsolatedAsyncioTestCase):
    """Test media player states and actions."""

    def test_supported_features_does_not_include_turn_off_or_turn_on(self) -> None:
        coord = FakeCoordinator()
        entry = types.SimpleNamespace(data={"host": "10.0.2.154"})
        player = LGMusicFlowMediaPlayer(coord, entry)
        features = player.supported_features
        self.assertEqual(features & MediaPlayerEntityFeature.TURN_OFF, 0)
        self.assertEqual(features & MediaPlayerEntityFeature.TURN_ON, 0)

    def test_state_playing(self) -> None:
        coord = FakeCoordinator({"play": {"playing": STATE_PLAYING}, "func": {"type": 0, "connect": 1}})
        entry = types.SimpleNamespace(data={"host": "10.0.2.154"})
        player = LGMusicFlowMediaPlayer(coord, entry)
        self.assertEqual(player.state, MediaPlayerState.PLAYING)

    def test_state_on_when_optical(self) -> None:
        coord = FakeCoordinator({"play": {"playing": -1}, "func": {"type": 4, "connect": 1}})
        entry = types.SimpleNamespace(data={"host": "10.0.2.154"})
        player = LGMusicFlowMediaPlayer(coord, entry)
        self.assertEqual(player.state, MediaPlayerState.ON)

    def test_state_on_when_arc_even_with_connect_zero(self) -> None:
        coord = FakeCoordinator({"play": {"playing": -1}, "func": {"type": 7, "connect": 0}})
        entry = types.SimpleNamespace(data={"host": "10.0.2.154"})
        player = LGMusicFlowMediaPlayer(coord, entry)
        self.assertEqual(player.state, MediaPlayerState.ON)

    def test_state_idle_when_wifi_and_connect_zero(self) -> None:
        coord = FakeCoordinator({"play": {"playing": -1}, "func": {"type": 0, "connect": 0}})
        entry = types.SimpleNamespace(data={"host": "10.0.2.154"})
        player = LGMusicFlowMediaPlayer(coord, entry)
        self.assertEqual(player.state, MediaPlayerState.IDLE)

    def test_state_idle_when_connected_wifi_not_playing(self) -> None:
        coord = FakeCoordinator({"play": {"playing": -1}, "func": {"type": 0, "connect": 1}})
        entry = types.SimpleNamespace(data={"host": "10.0.2.154"})
        player = LGMusicFlowMediaPlayer(coord, entry)
        self.assertEqual(player.state, MediaPlayerState.IDLE)

    async def test_async_turn_off_stops_playback_when_playing(self) -> None:
        coord = FakeCoordinator({"play": {"playing": STATE_PLAYING}, "func": {"type": 0, "connect": 1}})
        entry = types.SimpleNamespace(data={"host": "10.0.2.154"})
        player = LGMusicFlowMediaPlayer(coord, entry)

        await player.async_turn_off()
        self.assertTrue(coord.client.media_stop_called)
        self.assertTrue(coord.refreshed)

    async def test_async_turn_off_noop_when_not_playing(self) -> None:
        coord = FakeCoordinator({"play": {"playing": -1}, "func": {"type": 4, "connect": 1}})
        entry = types.SimpleNamespace(data={"host": "10.0.2.154"})
        player = LGMusicFlowMediaPlayer(coord, entry)

        await player.async_turn_off()
        self.assertFalse(coord.client.media_stop_called)
        self.assertTrue(coord.refreshed)

    async def test_async_turn_on_preserves_physical_input(self) -> None:
        coord = FakeCoordinator({"play": {"playing": -1}, "func": {"type": 4, "connect": 1}})
        entry = types.SimpleNamespace(data={"host": "10.0.2.154"})
        player = LGMusicFlowMediaPlayer(coord, entry)

        await player.async_turn_on()
        self.assertIsNone(coord.client.function_set)
        self.assertTrue(coord.refreshed)

    async def test_async_turn_on_sets_wifi_when_already_on_wifi(self) -> None:
        coord = FakeCoordinator({"play": {"playing": -1}, "func": {"type": 0, "connect": 0}})
        entry = types.SimpleNamespace(data={"host": "10.0.2.154"})
        player = LGMusicFlowMediaPlayer(coord, entry)

        await player.async_turn_on()
        self.assertEqual(coord.client.function_set, 0)
        self.assertTrue(coord.refreshed)

    async def test_async_select_sound_mode(self) -> None:
        coord = FakeCoordinator({"eq": {"currenteq": 14}, "func": {"type": 4, "connect": 1}})
        entry = types.SimpleNamespace(data={"host": "10.0.2.154"})
        player = LGMusicFlowMediaPlayer(coord, entry)

        await player.async_select_sound_mode("Movie")
        self.assertEqual(coord.client.sound_mode_set, 13)
        self.assertTrue(coord.refreshed)

    async def test_flow_stream_suppresses_duration_and_position_only_while_active(
        self,
    ) -> None:
        coord = FakeCoordinator(
            {
                "play": {"playing": STATE_PLAYING, "duration": 9999, "position": 120},
                "func": {"type": 0, "connect": 1},
            }
        )
        entry = types.SimpleNamespace(data={"host": "10.0.2.154"})
        player = LGMusicFlowMediaPlayer(coord, entry)
        player._current_stream_is_flow = True

        self.assertIsNone(player.media_duration)
        self.assertIsNone(player.media_position)

        coord.data["play"]["playing"] = -1
        self.assertEqual(player.media_duration, 9999)
        self.assertEqual(player.media_position, 120)

        await player.async_select_source("Optical")
        self.assertFalse(player._current_stream_is_flow)
        coord.data["play"]["playing"] = STATE_PLAYING
        self.assertEqual(player.media_duration, 9999)
        self.assertEqual(player.media_position, 120)


class MediaPlayerGroupingTests(unittest.IsolatedAsyncioTestCase):
    """Test native LG Music Flow multi-room speaker grouping."""

    def _make_player(
        self,
        hass: types.SimpleNamespace,
        *,
        entity_id: str,
        host: str,
        model: str,
        name: str,
        btmac: str,
        groupid: str = "0",
        spktype: int = SPK_TYPE_STANDALONE,
    ) -> LGMusicFlowMediaPlayer:
        product_info = {
            "modelname": model,
            "info": {
                "name": name,
                "btmac": btmac,
                "wirelessmac": btmac,
                "groupid": groupid,
                "spktype": spktype,
                "functionlist": [0],
                "eqlist": [0],
            },
        }
        coord = FakeCoordinator(
            {"play": {"playing": -1}, "func": {"type": 0, "connect": 1}},
            host=host,
            product_info=product_info,
            hass=hass,
        )
        entry = types.SimpleNamespace(data={"host": host, "name": name})
        player = LGMusicFlowMediaPlayer(coord, entry)
        player.entity_id = entity_id
        player.hass = hass
        return player

    async def test_supported_features_includes_grouping(self) -> None:
        hass = types.SimpleNamespace(
            data={DOMAIN: {DATA_STREAM_MANAGER: FakeStreamManager()}}
        )
        player = self._make_player(
            hass,
            entity_id="media_player.h5_a",
            host="192.168.1.101",
            model="NP8540",
            name="H5 A",
            btmac="AA:BB:CC:DD:EE:01",
        )
        self.assertNotEqual(
            player.supported_features & MediaPlayerEntityFeature.GROUPING, 0
        )
        self.assertEqual(player.group_members, ["media_player.h5_a"])

    async def test_group_members_returns_master_first_when_grouped(self) -> None:
        hass = types.SimpleNamespace(
            data={DOMAIN: {DATA_STREAM_MANAGER: FakeStreamManager()}}
        )
        master = self._make_player(
            hass,
            entity_id="media_player.z_master",
            host="192.168.1.101",
            model="NP8540",
            name="Master",
            btmac="AA:BB:CC:DD:EE:01",
            groupid="101",
            spktype=SPK_TYPE_MASTER,
        )
        slave = self._make_player(
            hass,
            entity_id="media_player.a_slave",
            host="192.168.1.102",
            model="NP8540",
            name="Slave",
            btmac="AA:BB:CC:DD:EE:02",
            groupid="101",
            spktype=SPK_TYPE_SLAVE,
        )
        await master.async_added_to_hass()
        await slave.async_added_to_hass()

        self.assertEqual(
            master.group_members,
            ["media_player.z_master", "media_player.a_slave"],
        )
        self.assertEqual(
            slave.group_members,
            ["media_player.z_master", "media_player.a_slave"],
        )

        await slave.async_will_remove_from_hass()
        self.assertNotIn("media_player.a_slave", hass.data[DOMAIN][DATA_MEDIA_PLAYERS])

    async def test_async_join_players_pairs_slave_then_master_and_preserves_existing(
        self,
    ) -> None:
        hass = types.SimpleNamespace(
            data={DOMAIN: {DATA_STREAM_MANAGER: FakeStreamManager()}}
        )
        call_order: list[tuple[str, str]] = []

        p1 = self._make_player(
            hass,
            entity_id="media_player.h5_1",
            host="192.168.1.101",
            model="NP8540",
            name="H5 One",
            btmac="AA:BB:CC:DD:EE:01",
        )
        p2 = self._make_player(
            hass,
            entity_id="media_player.h5_2",
            host="192.168.1.102",
            model="NP8540",
            name="H5 Two",
            btmac="AA:BB:CC:DD:EE:02",
        )
        p3 = self._make_player(
            hass,
            entity_id="media_player.h5_3",
            host="192.168.1.103",
            model="NP8740",
            name="H7 Three",
            btmac="AA:BB:CC:DD:EE:03",
        )
        for player in (p1, p2, p3):
            await player.async_added_to_hass()
            orig_set_group = player.coordinator.client.async_set_group

            async def wrapped(
                grinfo: str,
                *,
                is_all_wired: bool = False,
                _orig=orig_set_group,
                _host=player.coordinator.client.host,
            ) -> None:
                call_order.append((_host, grinfo))
                await _orig(grinfo, is_all_wired=is_all_wired)

            player.coordinator.client.async_set_group = wrapped

        with self.assertRaises(Exception):
            await p1.async_join_players(["media_player.nonexistent"])

        await p1.async_join_players(["media_player.h5_2"])
        self.assertEqual([host for host, _ in call_order], ["192.168.1.102", "192.168.1.101"])
        self.assertTrue(p1.coordinator.product_info_refreshed)
        self.assertTrue(p2.coordinator.product_info_refreshed)

        # Simulate speaker product_info now reporting p1=master, p2=slave
        p1.coordinator.product_info["info"]["groupid"] = "101"
        p1.coordinator.product_info["info"]["spktype"] = SPK_TYPE_MASTER
        p2.coordinator.product_info["info"]["groupid"] = "101"
        p2.coordinator.product_info["info"]["spktype"] = SPK_TYPE_SLAVE

        call_order.clear()
        await p1.async_join_players(["media_player.h5_3"])
        self.assertEqual(
            [host for host, _ in call_order],
            ["192.168.1.103", "192.168.1.102", "192.168.1.101"],
        )
        self.assertIn("<ipAddr>192.168.1.102</ipAddr>", call_order[0][1])
        self.assertIn("<ipAddr>192.168.1.103</ipAddr>", call_order[0][1])

    async def test_async_unjoin_player_two_speaker_and_three_speaker_partial(
        self,
    ) -> None:
        hass = types.SimpleNamespace(
            data={DOMAIN: {DATA_STREAM_MANAGER: FakeStreamManager()}}
        )
        p1 = self._make_player(
            hass,
            entity_id="media_player.h5_1",
            host="192.168.1.101",
            model="NP8540",
            name="H5 One",
            btmac="AA:BB:CC:DD:EE:01",
            groupid="101",
            spktype=SPK_TYPE_MASTER,
        )
        p2 = self._make_player(
            hass,
            entity_id="media_player.h5_2",
            host="192.168.1.102",
            model="NP8540",
            name="H5 Two",
            btmac="AA:BB:CC:DD:EE:02",
            groupid="101",
            spktype=SPK_TYPE_SLAVE,
        )
        p3 = self._make_player(
            hass,
            entity_id="media_player.h5_3",
            host="192.168.1.103",
            model="NP8740",
            name="H7 Three",
            btmac="AA:BB:CC:DD:EE:03",
            groupid="101",
            spktype=SPK_TYPE_SLAVE,
        )
        for player in (p1, p2, p3):
            await player.async_added_to_hass()

        # Partial unjoin of one slave from a 3-speaker group
        await p2.async_unjoin_player()
        self.assertEqual([c[0] for c in p2.coordinator.client.commands], ["GROUP_DESTROY"])
        self.assertEqual([c[0] for c in p3.coordinator.client.commands], ["GROUP_SET"])
        self.assertEqual([c[0] for c in p1.coordinator.client.commands], ["GROUP_SET"])
        self.assertIn("<del><num>1</num><item id=\"1\"><ipAddr>192.168.1.102</ipAddr></item></del>", p1.coordinator.client.commands[0][1])

        # Dissolve remaining 2-speaker group when master unjoins
        p2.coordinator.product_info["info"]["spktype"] = SPK_TYPE_STANDALONE
        p2.coordinator.product_info["info"]["groupid"] = "0"
        p1.coordinator.client.commands.clear()
        p3.coordinator.client.commands.clear()

        await p1.async_unjoin_player()
        self.assertEqual([c[0] for c in p1.coordinator.client.commands], ["GROUP_DESTROY"])
        self.assertEqual([c[0] for c in p3.coordinator.client.commands], ["GROUP_DESTROY"])


if __name__ == "__main__":
    unittest.main()
