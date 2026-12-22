# LG MusicFlow (Legacy) for Home Assistant

[![HACS Default](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://github.com/hacs/default)
[![GitHub Release](https://img.shields.io/github/v/release/sidprax/ha-lg-musicflow)](https://github.com/sidprax/ha-lg-musicflow/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Validate with hassfest](https://github.com/sidprax/ha-lg-musicflow/actions/workflows/hassfest.yaml/badge.svg)](https://github.com/sidprax/ha-lg-musicflow/actions/workflows/hassfest.yaml)
[![HACS Action](https://github.com/sidprax/ha-lg-musicflow/actions/workflows/hacs.yaml/badge.svg)](https://github.com/sidprax/ha-lg-musicflow/actions/workflows/hacs.yaml)

A custom Home Assistant integration providing native local control and direct audio streaming for legacy **LG Music Flow** soundbars and speakers (including SJ9, SJ8, SJ7, SH7, LAS855M, H7, H5, H4, H3).

Unlike standard DLNA (which often fails with `UPnPError 705: Access denied` on LG speakers) or Google Cast (which is broken on legacy Cast 1.36 firmware with deprecated certificates), this integration speaks the native LG Music Flow protocol over TCP port `9741`.

---

## Features

- **Direct Audio Streaming (`play_media`)**: Streams audio URLs, live endless streams (internet radio, Music Assistant Spotify Connect), and TTS announcements directly to the speaker using LG's native playback protocol.
- **Native Multi-Room Speaker Grouping**: Supports Home Assistant's native `media_player.join` / `media_player.unjoin` actions to synchronize playback across multiple LG Music Flow speakers.
- **Full Playback Controls**: Play, Pause, Stop, Mute, Volume slider.
- **Dynamic Source Selection**: Auto-discovers and exposes all supported physical and wireless inputs (`Wi-Fi`, `Optical / HDMI ARC`, `Bluetooth`, `LG TV`, `HDMI`, `Portable`, etc.) both as media player sources and as a discrete `select` entity on the device page.
- **Equalizer & Sound Modes**: Auto-discovers supported sound presets (`Dolby Atmos`, `Bass Blast`, `Cinema`, `Music`, `Adaptive Sound Control`, `Standard`, etc.) exposed as a discrete `select` entity.
- **Subwoofer Control**: Real-time subwoofer dB slider (`-15 dB` to `+6 dB` with 1 dB steps).
- **Night Mode & Auto Power**: Switch entities for Night Mode (dynamic range compression) and Auto Power (which prevents the soundbar from automatically switching to Optical when a TV is in standby).
- **SSDP Auto-Discovery**: Automatically detected on your local network.
- **Music Assistant Compatible**: Seamlessly compatible with Music Assistant via the Home Assistant Player provider.
- **Guided Wi-Fi Setup Wizard**: Built-in config flow recovery wizard to configure and provision factory-reset speakers back onto your 2.4GHz Wi-Fi network.
- **Standalone Setup Script**: Includes a standalone tool (`tools/setup_soundbar_wifi.js`) that allows configuring a reset speaker from any computer without an app.
- **Configurable Polling & Standby Handling**: Native standby detection with automatic polling pause, allowing soundbars to sleep undisturbed with your TV or remote without being held awake by network traffic.

---

## Supported Devices

Any LG speaker or soundbar using the LG Music Flow / Smart Audio platform, including:
- **Soundbars**: SJ9 (Dolby Atmos), SJ8, SJ7, SH7, LAS855M, LAS750M, LAS950M
- **Wireless Speakers**: Music Flow H7 (NP8740), H5 (NP8540), H4 (NP8350), H3 (NP8340)
- **Bridges**: MR140

---

## Installation

### Method 1: HACS (Recommended)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=sidprax&repository=ha-lg-musicflow&category=integration)

1. Click the button above to open the repository in HACS, or in Home Assistant go to **HACS > Integrations**.
2. Search for **LG MusicFlow (Legacy)**.
3. Click **Download**, then restart Home Assistant.

### Method 2: Manual Installation

1. Download the latest release from the [Releases](https://github.com/sidprax/ha-lg-musicflow/releases) page.
2. Copy the `custom_components/lg_musicflow` folder into your Home Assistant `<config>/custom_components/` directory.
3. Restart Home Assistant.

---

## Configuration

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=lg_musicflow)

1. Click the button above, or go to **Settings > Devices & Services > Add Integration**.
2. Search for **LG MusicFlow (Legacy)** (or click **Configure** if automatically discovered via SSDP).
3. Enter your speaker's IP address (port `9741`).

### Integration Options

Click **Configure** on the integration card under **Settings > Devices & Services > LG MusicFlow** to adjust options:
- **Active status polling interval**: Seconds between polls while actively playing or in use (3–60s, default: `6`). During active media streaming, a fast 3-second interval is automatically used for smooth position and volume tracking.
- **Pause polling during standby**: Enabled by default (`true`). Pauses network polling and closes the TCP socket when the speaker is idle or in standby. **Required for LG soundbars to enter and stay in sleep mode.**

### Speaker Reset & Wi-Fi Provisioning

If your speaker was factory reset or lost its Wi-Fi connection, select **Speaker not found / Reset & Wi-Fi Setup Wizard** during setup:
- **Option 1 (Ethernet - Recommended)**: Plug the speaker into your router/switch with an Ethernet cable temporarily. Home Assistant will push your 2.4GHz Wi-Fi credentials and complete registration (`SPK_ADD_SET`), after which you can unplug the cable.
- **Option 2 (Wi-Fi Hotspot via PC)**: Put the speaker into setup mode (press & hold the Wi-Fi/Add button for 5–10s until the LED flashes; on **H3 / NP8340**, unplug Ethernet first and short-press **Wi-Fi Setup** until the LED alternates white/red). Connect your computer to `MusicFlow_Setup_xxxx` and run:
  ```bash
  node tools/setup_soundbar_wifi.js
  ```
  After sending Wi-Fi credentials, the script prompts you to reconnect to your home network and sends `SPK_ADD_SET` to the speaker's LAN IP so credentials persist across reboots (required on models like H3/NP8340, which otherwise drop off Wi-Fi after ~90–120 seconds). You can also run that step standalone later with:
  ```bash
  node tools/setup_soundbar_wifi.js --finish <SPEAKER_LAN_IP> "Speaker Name"
  ```

---

## Power, Standby & Polling Behavior

### Audio Endpoint Architecture (No Network Power Switch)
Like Sonos, Google Cast, and standard DLNA renderers, LG Music Flow speakers and soundbars operate as network audio endpoints. The LG network protocol does not include a command to cut AC power or force hardware standby over the network (the original LG mobile app did not include a power switch for this reason).

Hardware power is managed through three local mechanisms:
1. **HDMI-CEC (SIMPLINK)**: Your connected TV automatically turns the soundbar on and off.
2. **Physical IR remote / hardware power button**: Directly switches the hardware power state.
3. **Auto-Power timer**: The soundbar automatically powers down into low-power sleep after 15 minutes of silence.

To reflect the true hardware capabilities and avoid state desynchronization, the media player entity does not expose a hardware power toggle. Volume, mute, input source, equalizer presets, and streaming controls remain active and accessible at all times. Calling `media_player.media_stop` (or `media_player.turn_off`) stops active Wi-Fi streaming and releases network resources.

### Standby & Polling Pause
LG soundbar hardware treats any incoming TCP connection on port `9741` as an active controller session. If Home Assistant polls the soundbar while it is in standby, the incoming network connection immediately wakes up the display and hardware.

**Any continuous network polling will prevent the soundbar from entering or staying in standby.**

To ensure soundbars can sleep undisturbed with your TV or remote:
- **Idle / TV Inputs (ARC, Optical, HDMI)**: Home Assistant automatically pauses background network polling and closes the TCP connection.
- **Active Streaming**: While actively playing media or TTS from Home Assistant, adaptive polling tracks playback position and status. When playback stops, polling pauses and the socket closes so the speaker can sleep.

### Seamless Waking
Any action triggered from Home Assistant instantly reconnects, wakes the soundbar, and updates status:
- Playing music, radio, or TTS announcements (`play_media`)
- Adjusting volume or toggling mute
- Selecting an input source or sound mode (equalizer preset)

---

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
