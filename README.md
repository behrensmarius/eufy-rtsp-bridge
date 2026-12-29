# eufy-rtsp-bridge

[Deutsche Fassung](README.de.md)

RTSP and WebRTC for Eufy cameras that only offer P2P, such as battery cameras and doorbells.
One Python file, standard library only, used as an `exec` source of [go2rtc](https://github.com/AlexxIT/go2rtc).

- **Starts on demand.** The camera wakes up when the first viewer connects.
- **Stops by itself.** The camera is released when the last viewer leaves.
- **Shared.** All viewers use the same camera stream.
- **Battery guard.** A forgotten viewer is cut off after 5 minutes.

```
viewer ── RTSP / WebRTC / MSE ── go2rtc ── bridge.py ── eufy-security-ws ── P2P ── camera
```

## What it does not do

- It does not make cameras respond faster. A sleeping camera still has to be woken up, and Eufy decides whether the P2P connection is local or goes through its servers.
- It is not meant for continuous recording. That would drain a battery camera quickly.
- If your camera has a native RTSP option, use that instead.

## Requirements

- [eufy-security-ws](https://github.com/bropat/eufy-security-ws), already connected to your cameras. In Home Assistant this is the *eufy-security-ws* app.
- go2rtc 1.10.0 (the tested version), for example the one that comes with the [WebRTC Camera](https://github.com/AlexxIT/WebRTC) integration.
- Python 3.9 or newer on the machine or in the container where go2rtc runs.

## Installation (Home Assistant with WebRTC Camera)

1. Get the files, either way:
   - **Marketplace** (built into current Home Assistant versions): *Settings > Marketplace > Add from link*, enter `behrensmarius/eufy-rtsp-bridge`, then install it.
   - **By hand:** copy the folder `custom_components/eufy_rtsp_bridge` to `/config/custom_components/`.
2. Add a stream per camera to `/config/go2rtc.yaml`. Replace the serial number with that of your camera:

   ```yaml
   streams:
     eufy_doorbell: exec:python3 /config/custom_components/eufy_rtsp_bridge/bridge.py T8210XXXXXXXXXXX#killsignal=15#killtimeout=5
   ```

   `killsignal=15` lets the script release the camera properly. Keep it.
3. Restart go2rtc, or Home Assistant.

If eufy-security-ws runs on another machine, add `--host` and `--port` after the serial number.

The folder is laid out as an integration so that Home Assistant can install and update it. There is nothing to set up under *Devices & services*.

## Updates

New versions appear in Home Assistant like any other update. The next stream already uses the new version. Home Assistant may still suggest a restart; this script does not need it.

## Usage

RTSP, for example in VLC:

```
rtsp://USER:PASSWORD@YOUR-HOST:8554/eufy_doorbell
```

Home Assistant dashboard:

```yaml
type: custom:webrtc-camera
url: eufy_doorbell
```

Opening the dashboard starts the camera.

## Options

| Option | Default | Meaning |
|---|---|---|
| `--host`, `--port` | `127.0.0.1`, `3000` | Address of eufy-security-ws |
| `--max-seconds` | `300` | End the stream after this time, `0` = never |
| `--release-seconds` | `90` | After the limit: pause without viewers before a new stream may start |
| `--start-timeout` | `20` | Seconds to wait for the first data |
| `--stall-timeout` | `15` | Seconds without data before giving up |
| `--attempts` | `2` | Start attempts |
| `--audio` | off | Write the audio track instead of the video. Not tested with a real camera |

## Security

- Set a user name and password for both `rtsp` and `api` in `go2rtc.yaml`.
- eufy-security-ws has no login of its own. Do not expose port 3000 to untrusted networks.

## Tested with

Home Assistant 2026.12, eufy-security-ws 3.1.0, go2rtc 1.10.0.

| Camera | Time to first picture |
|---|---|
| T8210C doorbell on a T8020 HomeBase | 1.4 to 2.4 s |
| T8134 battery camera, two units | about 5 s asleep, 0.7 to 1.6 s if just used |

These are a few measurements in one home, not a benchmark. H.265 is handled in the code but has not been tested with a real camera.

## Troubleshooting

Messages of the script start with `eufy-rtsp-bridge:` and appear in the go2rtc log if its `exec` log level is `debug`.

- *time limit reached earlier*: close all viewers and wait 90 seconds.
- *no data from the camera*: the camera did not wake up. Check it in the Eufy app.

## Development

```
python3 -m unittest discover tests
```

The tests use a fake eufy-security-ws server and need no camera.

To release a version, change it in `manifest.json` and in `bridge.py` and push to `main`. GitHub creates the release once the tests pass.

## License

MIT. Not affiliated with Eufy or Anker.
