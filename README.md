# BWT Cosmy - Home Assistant
BWT Cosmy robot cleaner integration for Home Assistant through Bluetooth.

![Home Assistant Cosmy integration](image.png)

## Features
- Control your BWT Cosmy robot via Bluetooth
- On/Off switch entity
- Status reporting (On/Off, cleaning time remaining, in water)
- Persistent operating-hours sensor
- UI-based setup (no YAML required)
- Multi-language config flow (English, French, Spanish)
- Automatic discovery of the robot via Bluetooth

## Requirements
- Home Assistant 2023.6 or newer recommended
- Bluetooth adapter or proxy supported by your system

## Installation
1. Install [HACS](https://www.hacs.xyz/docs/use/download/download/) (if not already installed).
2. Add `https://github.com/Hyrla/integration_bwt_cosmy_ha` as a custom repository on HACS and search for "BWT Cosmy" integration to install it.
3. Go to **Settings > Devices & Services**, your BWT Cosmy robot should appear automatically on top of the page if the Bluetooth adapter is working and in range.
4. If it doesn't appear, you can manually add it by clicking on **Add Integration** and searching for "BWT Cosmy". Enter the robot's Bluetooth MAC address (e.g. `48:70:1E:67:3E:55`) and a name for the device.

## Usage
- Use the switch entity to turn the robot ON or OFF.
- **Cleaning** reports and controls the robot's cleaning state. Its
  `minutes_remaining` attribute is retained for backwards compatibility.
- **Time remaining** reports the cleaning time left in minutes.
- **In water** is a moisture sensor derived from the status payload.
- **Operating hours** accumulates the periods in which Home Assistant observes
  the robot cleaning. Its value is restored after Home Assistant restarts.

The operating-hours value is tracked by the integration, not read from the
robot. Time spent cleaning while Home Assistant, the integration, or Bluetooth
is unavailable is not included.

## Protocol and device data

The integration writes the status command to BLE characteristic `FFF3` and
receives its 20-byte response as a notification from `FFF4`. The following
fields in that response are currently known:

| Bytes | Meaning |
| --- | --- |
| `0..4` | Status-frame header (`ff a5 3a 13 84`) |
| `5`, bit 7 | Cleaning state |
| `6..7`, little endian | Remaining minutes while cleaning |
| `16..19` | Current in-water indication used by the integration |

The remaining bytes have not been validated against enough device captures to
assign a reliable meaning. In particular, the available payload cannot safely
identify a full filter, so this integration does **not** expose a "filter full"
sensor.

To help extend protocol support, enable debug logging and capture status frames
while the filter is known to be empty and full:

```yaml
logger:
  default: info
  logs:
    custom_components.bwt_cosmy: debug
```

Relevant log entries start with `[bwt_cosmy] RAW notify`. Redact the Bluetooth
address if sharing captures publicly. A pair of reproducible captures can then
be used to identify the filter-full flag without guessing.

## Architecture

- `config_flow.py` validates and discovers BLE devices.
- `coordinator.py` owns the BLE connection, scheduled refreshes, commands, and
  status-frame parsing.
- `switch.py`, `sensor.py`, and `binary_sensor.py` subscribe to coordinator
  dispatcher signals and expose Home Assistant entities.
- The coordinator refreshes every 20 seconds and uses bounded connection and
  refresh timeouts with exponential retry backoff.

All status and control paths use the same coordinator, avoiding simultaneous
BLE connections and ensuring every entity receives a consistent device state.

## Troubleshooting
- Make sure your Bluetooth adapter is working and accessible to Home Assistant.
- The robot's station must be powered and in range. **The Cosmy Bluetooth antenna is really really weak**.
- If you have issues, check the Home Assistant logs for errors from `bwt_cosmy`. (``cat home-assistant.log | grep bwt_cosmy``)

## Links
- [GitHub](https://github.com/Hyrla/integration_bwt_cosmy_ha)
- [Issue Tracker](https://github.com/Hyrla/integration_bwt_cosmy_ha/issues)

## Supported Robot Models
- BWT Cosmy 200
- Other (if you have a different model, please report it) *FSA1800 may work, but I don't have it to test*

## AI usage disclaimer
This integration was developed with the help of AI tools.

*Edit: it was 100% vibe coded*