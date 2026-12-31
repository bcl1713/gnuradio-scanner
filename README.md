# GNU Radio scanner — review snapshot

Review snapshot initially collected 2026-12-31 UTC from the deployed Jeep SDR Raspberry Pi services, with subsequent updates from the live deployment and development workspaces. This repository is for code review, not a deployment recipe or a continuously synchronized source of truth. Receiver, stream wrapper, controller production files and browser interface were compared with the live Pi for this update; supporting tests came from the development workspace. No live files were modified.

## Scope

- `controller/`: deployed scanner controller, HTTP API, scheduler and receiver transport, with deployed tests.
- `ui/`: deployed browser interface and its JavaScript unit tests.
- `noaa_prototype.py`, `noaa_stream.py`: deployed GNU Radio receiver and Icecast stream wrapper.
- `readiness.py`, `handoff.py`: deployed service readiness and handoff helpers.
- `services/units/`: deployed user-systemd service definitions.
- `test_receiver.py`, `test_integration.py`, `test_audio.py`, `test_spectrum.py`: supporting receiver tests from the development workspace. Some tests have only their repository-relative paths adjusted for this snapshot.

The snapshot deliberately excludes Icecast configuration and credentials, station presets, controller state, audio captures, journals, logs, Python caches, historical backups, and the older Gqrx dashboard. The deployment needs separately provisioned configuration, software, GNU Radio/osmosdr, an SDR, Icecast and FFmpeg. Its service files refer to host-specific paths and a private network address; they should not be installed unchanged on another host. No license is specified; no permission to reuse is implied.

## Safety and limitations

The controller is unauthenticated and unencrypted: anyone who can reach its listening interface can control the receiver. Network isolation is required; do not expose it to the Internet. Signal strength and timing are not proof of reception or reliable scanning. This is experimental software, not an emergency-monitoring system. Tests with mocks cannot verify radio tuning, DSP settling, actual audio, reboot recovery or hardware behavior. The user-service units and handoff code are included as observed, not as a recommendation to run them.

## Tests

Run from the repository root:

```sh
python3 -m unittest discover -s controller -v
python3 -m unittest discover -s . -p 'test_*.py' -v
node ui/test_controller_adapter.js
node ui/test_gnuradio_ui.js
```

The root audio and spectrum tests require NumPy. The controller tests include a browser integration test when Playwright and a browser are available. GNU Radio-dependent tests may skip where its Python modules are unavailable. The suite does not establish production readiness.
