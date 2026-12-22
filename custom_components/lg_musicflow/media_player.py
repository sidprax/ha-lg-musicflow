"""Media Player platform for LG MusicFlow (Legacy)."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlsplit

from homeassistant.components import media_source
from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
    async_process_play_media_url,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .client import LGMusicFlowError, build_group_info_xml
from .const import (
    DATA_MEDIA_PLAYERS,
    DATA_STREAM_MANAGER,
    DOMAIN,
    EQUALIZER_MAP,
    EQUALIZER_REVERSE_MAP,
    FUNCTION_MAP,
    FUNCTION_REVERSE_MAP,
    SPK_TYPE_MASTER,
    SPK_TYPE_SLAVE,
    SPK_TYPE_STANDALONE,
    STATE_BUFFERING,
    STATE_PAUSED,
    STATE_PLAYING,
    resolve_speaker_mac,
)
from .coordinator import LGMusicFlowCoordinator
from .stream import LGMusicFlowStreamError, LGMusicFlowStreamManager

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the LG Music Flow media player entity."""
    coordinator: LGMusicFlowCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([LGMusicFlowMediaPlayer(coordinator, entry)])


class LGMusicFlowMediaPlayer(
    CoordinatorEntity[LGMusicFlowCoordinator], MediaPlayerEntity
):
    """Representation of an LG Music Flow soundbar/speaker."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_device_class = MediaPlayerDeviceClass.SPEAKER

    def __init__(self, coordinator: LGMusicFlowCoordinator, entry: ConfigEntry) -> None:
        """Initialize the media player."""
        super().__init__(coordinator)
        self._entry = entry
        self._stream_manager: LGMusicFlowStreamManager = coordinator.hass.data[DOMAIN][
            DATA_STREAM_MANAGER
        ]
        self._current_stream_id: str | None = None
        self._current_stream_is_flow = False

        info = coordinator.product_info.get("info", {})
        self._mac = resolve_speaker_mac(info, entry.data["host"])
        self._model = coordinator.product_info.get("modelname", "Music Flow")
        self._sw_version = info.get("bever")
        self._attr_unique_id = f"{self._mac}_media_player"

        # Build dynamic source list based on what this speaker model reports
        raw_func_list = info.get("functionlist", [])
        self._sources = [
            FUNCTION_MAP[code] for code in raw_func_list if code in FUNCTION_MAP
        ]
        if not self._sources:
            self._sources = list(FUNCTION_MAP.values())

        # Build dynamic sound mode list based on what this speaker model reports
        raw_eq_list = info.get("eqlist", [])
        self._sound_modes = [
            EQUALIZER_MAP[code] for code in raw_eq_list if code in EQUALIZER_MAP
        ]
        if not self._sound_modes:
            self._sound_modes = [
                "Standard",
                "Cinema",
                "Music",
                "Bass Blast",
                "Dolby Atmos",
                "Adaptive Sound Control (ASC)",
            ]

    async def async_added_to_hass(self) -> None:
        """Register entity in domain player lookup for multi-room grouping."""
        await super().async_added_to_hass()
        hass = getattr(self, "hass", None) or self.coordinator.hass
        if self.entity_id:
            hass.data.setdefault(DOMAIN, {}).setdefault(DATA_MEDIA_PLAYERS, {})[
                self.entity_id
            ] = self

    async def async_will_remove_from_hass(self) -> None:
        """Unregister entity from domain player lookup."""
        hass = getattr(self, "hass", None) or self.coordinator.hass
        players = hass.data.get(DOMAIN, {}).get(DATA_MEDIA_PLAYERS, {})
        if self.entity_id:
            players.pop(self.entity_id, None)
        await super().async_will_remove_from_hass()

    @property
    def device_info(self) -> DeviceInfo:
        """Return device information."""
        return DeviceInfo(
            identifiers={(DOMAIN, self._mac)},
            name=self._entry.data.get(CONF_NAME, f"LG {self._model}"),
            manufacturer="LG Electronics",
            model=self._model,
            sw_version=self._sw_version,
        )

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        """Flag media player features that are supported."""
        return (
            MediaPlayerEntityFeature.VOLUME_SET
            | MediaPlayerEntityFeature.VOLUME_MUTE
            | MediaPlayerEntityFeature.VOLUME_STEP
            | MediaPlayerEntityFeature.SELECT_SOURCE
            | MediaPlayerEntityFeature.SELECT_SOUND_MODE
            | MediaPlayerEntityFeature.PLAY_MEDIA
            | MediaPlayerEntityFeature.PLAY
            | MediaPlayerEntityFeature.PAUSE
            | MediaPlayerEntityFeature.STOP
            | MediaPlayerEntityFeature.MEDIA_ANNOUNCE
            | MediaPlayerEntityFeature.BROWSE_MEDIA
            | MediaPlayerEntityFeature.GROUPING
        )

    @property
    def state(self) -> MediaPlayerState:
        """Return the state of the player."""
        if not self.coordinator.data:
            return MediaPlayerState.OFF

        play_data = self.coordinator.data.get("play", {})
        play_code = play_data.get("playing", -1)

        if play_code == STATE_PLAYING:
            return MediaPlayerState.PLAYING
        if play_code == STATE_PAUSED:
            return MediaPlayerState.PAUSED
        if play_code == STATE_BUFFERING:
            return MediaPlayerState.BUFFERING

        func = self.coordinator.data.get("func", {})
        func_type = func.get("type", 0)

        # Physical inputs (Bluetooth, Aux, Optical, HDMI, ARC, Optical/ARC)
        if func_type in (1, 3, 4, 6, 7, 15):
            return MediaPlayerState.ON

        return MediaPlayerState.IDLE

    @property
    def volume_level(self) -> float | None:
        """Volume level of the media player (0..1)."""
        vol = self.coordinator.data.get("settings", {}).get("vol")
        if vol is None:
            vol = self.coordinator.product_info.get("info", {}).get("vol")
        if vol is not None:
            return max(0.0, min(1.0, float(vol) / 100.0))
        return None

    @property
    def is_volume_muted(self) -> bool | None:
        """Boolean if volume is currently muted."""
        return self.coordinator.data.get("func", {}).get("mute")

    @property
    def source_list(self) -> list[str]:
        """List of available input sources."""
        return self._sources

    @property
    def source(self) -> str | None:
        """Current input source."""
        fn_code = self.coordinator.data.get("func", {}).get("type")
        if fn_code in (4, 7, 15) and "Optical / HDMI ARC" in self._sources:
            return "Optical / HDMI ARC"
        return FUNCTION_MAP.get(fn_code)

    @property
    def sound_mode_list(self) -> list[str]:
        """List of available sound modes (equalizer presets)."""
        return self._sound_modes

    @property
    def sound_mode(self) -> str | None:
        """Current sound mode (equalizer preset)."""
        eq_code = self.coordinator.data.get("eq", {}).get("currenteq")
        return EQUALIZER_MAP.get(eq_code)

    @property
    def media_title(self) -> str | None:
        """Title of current playing media."""
        return self.coordinator.data.get("play", {}).get("title") or None

    @property
    def media_artist(self) -> str | None:
        """Artist of current playing media."""
        return self.coordinator.data.get("play", {}).get("artist") or None

    @property
    def _is_active_flow_playback(self) -> bool:
        """Return True while actively playing a continuous Music Assistant flow."""
        return self._current_stream_is_flow and self.state in (
            MediaPlayerState.PLAYING,
            MediaPlayerState.PAUSED,
            MediaPlayerState.BUFFERING,
        )

    @property
    def media_duration(self) -> int | None:
        """Duration of current playing media in seconds."""
        if self._is_active_flow_playback:
            return None  # LG reports a synthetic queue duration, not track duration.
        dur = self.coordinator.data.get("play", {}).get("duration")
        return int(dur) if dur else None

    @property
    def media_position(self) -> int | None:
        """Position of current playing media in seconds."""
        if self._is_active_flow_playback:
            return None  # LG reports cumulative queue time, not track position.
        pos = self.coordinator.data.get("play", {}).get("position")
        return int(pos) if pos is not None else None

    async def async_set_volume_level(self, volume: float) -> None:
        """Set volume level, range 0..1."""
        target_vol = round(volume * 100)
        await self.coordinator.client.async_set_volume(target_vol)
        await self.coordinator.async_request_refresh()

    async def async_mute_volume(self, mute: bool) -> None:
        """Mute (true) or unmute (false) media player."""
        await self.coordinator.client.async_set_mute(mute)
        await self.coordinator.async_request_refresh()

    async def async_select_source(self, source: str) -> None:
        """Select input source."""
        fn_code = FUNCTION_REVERSE_MAP.get(source)
        if fn_code is not None:
            self._current_stream_is_flow = False
            await self.coordinator.client.async_set_function(fn_code)
            await self.coordinator.async_request_refresh()

    async def async_select_sound_mode(self, sound_mode: str) -> None:
        """Select sound mode (equalizer preset)."""
        eq_code = EQUALIZER_REVERSE_MAP.get(sound_mode)
        if eq_code is not None:
            await self.coordinator.client.async_set_sound_mode(eq_code)
            await self.coordinator.async_request_refresh()

    async def async_media_play(self) -> None:
        """Send play command."""
        await self.coordinator.client.async_media_play()
        await self.coordinator.async_request_refresh()

    async def async_media_pause(self) -> None:
        """Send pause command."""
        await self.coordinator.client.async_media_pause()
        await self.coordinator.async_request_refresh()

    async def async_media_stop(self) -> None:
        """Send stop command."""
        if self.state in (
            MediaPlayerState.PLAYING,
            MediaPlayerState.PAUSED,
            MediaPlayerState.BUFFERING,
        ):
            try:
                await self.coordinator.client.async_media_stop()
            except LGMusicFlowError as err:
                _LOGGER.debug("Unable to stop LG Music Flow playback: %s", err)
        await self._stream_manager.async_release(self._current_stream_id)
        self._current_stream_id = None
        self._current_stream_is_flow = False
        if self.coordinator.pause_standby:
            self.coordinator.update_interval = None
            await self.coordinator.client.async_close()
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off media player (stops active streaming playback)."""
        await self.async_media_stop()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on media player (ensures speaker is awake on Wi-Fi)."""
        func = self.coordinator.data.get("func", {}) if self.coordinator.data else {}
        func_type = func.get("type", 0)
        if func_type not in (1, 3, 4, 6, 7, 15):
            await self.coordinator.client.async_set_function(0)
        await self.coordinator.async_request_refresh()

    async def async_play_media(
        self,
        media_type: MediaType | str,
        media_id: str,
        **kwargs: Any,
    ) -> None:
        """Play a piece of media."""
        if media_source.is_media_source_id(media_id):
            sourced_media = await media_source.async_resolve_media(
                self.hass, media_id, self.entity_id
            )
            media_id = sourced_media.url

        media_id = async_process_play_media_url(self.hass, media_id)

        extra = kwargs.get("extra") or {}
        metadata = extra.get("metadata") or {}
        title = metadata.get("title") or extra.get("title") or "Home Assistant"
        artist = metadata.get("artist") or extra.get("artist") or "Media Player"
        duration = int(
            metadata.get("duration")
            or extra.get("duration")
            or extra.get("media_duration")
            or 0
        )
        if duration <= 0:
            duration = self._music_assistant_duration(media_id)
        content_type_hint = str(media_type) if "/" in str(media_type) else None

        try:
            prepared = await self._stream_manager.async_prepare(
                media_id,
                allowed_host=self._entry.data[CONF_HOST],
                content_type_hint=content_type_hint,
                duration=duration,
            )
        except LGMusicFlowStreamError as err:
            raise HomeAssistantError(str(err)) from err

        self._current_stream_id = prepared.object_id
        self._current_stream_is_flow = prepared.is_flow
        _LOGGER.info(
            "Streaming prepared object %s to LG Music Flow %s",
            prepared.object_id,
            self.name,
        )
        try:
            await self.coordinator.client.async_play_media(
                prepared.url,
                title=title,
                artist=artist,
                duration=duration,
                object_id=prepared.object_id,
            )
        except Exception:
            await self._stream_manager.async_release(prepared.object_id)
            self._current_stream_id = None
            self._current_stream_is_flow = False
            raise
        await self.coordinator.async_request_refresh()

    def _music_assistant_duration(self, media_id: str | None = None) -> int:
        """Return the active Music Assistant wrapper's or group's reported duration."""
        media_path = urlsplit(media_id).path if media_id else ""
        path_segments = {seg for seg in media_path.split("/") if seg}
        fallback_duration = 0
        for state in self.hass.states.async_all("media_player"):
            if state.attributes.get("app_id") != "music_assistant":
                continue
            duration = int(state.attributes.get("media_duration") or 0)
            if duration <= 0:
                continue
            active_queue = state.attributes.get("active_queue")
            if active_queue == self.entity_id:
                return duration
            if active_queue and active_queue in path_segments:
                return duration
            if (
                state.attributes.get("friendly_name") == self.name
                or getattr(state, "name", None) == self.name
            ):
                fallback_duration = duration
        return fallback_duration

    async def async_browse_media(
        self,
        media_content_type: str | None = None,
        media_content_id: str | None = None,
    ) -> Any:
        """Implement the websocket media browsing helper."""
        return await media_source.async_browse_media(
            self.hass,
            media_content_id,
            content_filter=lambda item: item.media_content_type.startswith("audio/"),
        )

    def _registered_players(self) -> dict[str, LGMusicFlowMediaPlayer]:
        """Return all registered LG Music Flow media players in hass.data."""
        return self.coordinator.hass.data.get(DOMAIN, {}).get(DATA_MEDIA_PLAYERS, {})

    @property
    def _group_id(self) -> str | None:
        """Return the speaker's active group ID, or None if ungrouped."""
        gid = self.coordinator.product_info.get("info", {}).get("groupid")
        if gid in (None, "", 0, "0"):
            return None
        return str(gid)

    @property
    def _speaker_type(self) -> int:
        """Return the speaker's grouping role (0=standalone, 1=master, 2=slave)."""
        return int(
            self.coordinator.product_info.get("info", {}).get(
                "spktype", SPK_TYPE_STANDALONE
            )
        )

    @property
    def _bt_mac(self) -> str:
        """Return the Bluetooth or wireless MAC address used as MUSICFLOW device ID."""
        info = self.coordinator.product_info.get("info", {})
        return str(info.get("btmac") or info.get("wirelessmac") or "")

    @property
    def _speaker_name(self) -> str:
        """Return the speaker display name for group XML payloads."""
        info = self.coordinator.product_info.get("info", {})
        return str(
            info.get("name") or self._entry.data.get(CONF_NAME, f"LG {self._model}")
        )

    def _group_peers(self) -> list[LGMusicFlowMediaPlayer]:
        """Return registered players sharing this speaker's active group."""
        gid = self._group_id
        if self._speaker_type not in (SPK_TYPE_MASTER, SPK_TYPE_SLAVE) or not gid:
            return []
        return [
            player
            for player in self._registered_players().values()
            if player._group_id == gid
            and player._speaker_type in (SPK_TYPE_MASTER, SPK_TYPE_SLAVE)
        ]

    @property
    def group_members(self) -> list[str] | None:
        """Return entity IDs of speakers in the current group, master first."""
        peers = self._group_peers()
        if peers:
            ordered = sorted(
                peers,
                key=lambda p: (
                    0 if p._speaker_type == SPK_TYPE_MASTER else 1,
                    p.entity_id or "",
                ),
            )
            return [p.entity_id for p in ordered if p.entity_id]
        return [self.entity_id] if self.entity_id else None

    async def _apply_group_topology(
        self,
        master: LGMusicFlowMediaPlayer,
        slaves: list[LGMusicFlowMediaPlayer],
        *,
        deleted: list[str] | None = None,
        group_id: str | None = None,
    ) -> None:
        """Send GROUP_SET XML to slaves then master and refresh product info."""
        grinfo = build_group_info_xml(
            master.coordinator.client.host,
            master._speaker_name,
            master._bt_mac,
            [(slave.coordinator.client.host, slave._model) for slave in slaves],
            deleted=deleted,
            group_id=group_id,
        )
        targets = [*slaves, master]
        try:
            for player in targets:
                await player.coordinator.client.async_set_group(grinfo)
        except LGMusicFlowError as err:
            raise HomeAssistantError(
                f"Failed to update LG Music Flow group: {err}"
            ) from err
        for player in targets:
            await player.coordinator.async_refresh_product_info()

    async def async_join_players(self, group_members: list[str]) -> None:
        """Join other LG Music Flow speakers to this speaker as group master."""
        registered = self._registered_players()
        slaves: list[LGMusicFlowMediaPlayer] = []
        seen_ids: set[str] = set()
        if self.entity_id:
            seen_ids.add(self.entity_id)

        for entity_id in group_members:
            if entity_id == self.entity_id:
                continue
            target = registered.get(entity_id)
            if target is None:
                raise HomeAssistantError(
                    f"Unknown LG Music Flow speaker: {entity_id}"
                )
            if entity_id not in seen_ids:
                slaves.append(target)
                seen_ids.add(entity_id)

        if self._speaker_type == SPK_TYPE_MASTER:
            for peer in self._group_peers():
                if peer is not self and peer.entity_id not in seen_ids:
                    slaves.append(peer)
                    if peer.entity_id:
                        seen_ids.add(peer.entity_id)

        if not slaves:
            raise HomeAssistantError(
                "At least one other LG Music Flow speaker is required to form a group"
            )

        await self._apply_group_topology(self, slaves)

    async def async_unjoin_player(self) -> None:
        """Unjoin this speaker from its multi-speaker group."""
        peers = self._group_peers()
        master = next(
            (p for p in peers if p._speaker_type == SPK_TYPE_MASTER), None
        )
        slaves = [p for p in peers if p._speaker_type == SPK_TYPE_SLAVE]

        if (
            self._speaker_type == SPK_TYPE_SLAVE
            and master is not None
            and len(slaves) >= 2
        ):
            remaining = [p for p in slaves if p is not self]
            try:
                await self._apply_group_topology(
                    master,
                    remaining,
                    deleted=[self.coordinator.client.host],
                    group_id=master._group_id,
                )
                await self.coordinator.client.async_destroy_group()
            except LGMusicFlowError as err:
                raise HomeAssistantError(
                    f"Failed to leave LG Music Flow group: {err}"
                ) from err
            await self.coordinator.async_refresh_product_info()
            return

        targets = (
            sorted(
                peers,
                key=lambda p: 0 if p._speaker_type == SPK_TYPE_SLAVE else 1,
            )
            if peers
            else [self]
        )
        try:
            for player in targets:
                await player.coordinator.client.async_destroy_group()
        except LGMusicFlowError as err:
            raise HomeAssistantError(
                f"Failed to dissolve LG Music Flow group: {err}"
            ) from err
        for player in targets:
            await player.coordinator.async_refresh_product_info()
