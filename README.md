# Resideo Leak Detectors for Home Assistant

[![Release](https://img.shields.io/github/v/release/W0GER/ha-resideo-leak)](https://github.com/W0GER/ha-resideo-leak/releases/latest)
[![CI](https://github.com/W0GER/ha-resideo-leak/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/W0GER/ha-resideo-leak/actions/workflows/ci.yml)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.10.4%2B-41BDF5?logo=homeassistant&logoColor=white)](https://www.home-assistant.io/)
[![Marketplace](https://img.shields.io/badge/Marketplace-add%20from%20link-41BDF5)](#2-install-the-integration)
[![License: MIT](https://img.shields.io/github/license/W0GER/ha-resideo-leak)](LICENSE)

A custom integration for **Resideo / Honeywell Home WiFi Water Leak and Freeze
Detectors (L1)**. It talks to the official Honeywell Home developer API using
OAuth2 and Home Assistant's built-in Application Credentials. No Homebridge or
other bridge is needed.

> **Status:** early release. It runs on two real L1 detectors: temperature,
> humidity, battery and connectivity report correctly. The leak and freeze-risk
> alerts are covered by automated tests but haven't yet been triggered by real
> water or cold. Please report anything that looks wrong, with a
> [diagnostics](#diagnostics) download.

## Entities (per detector)

| Entity | Type | Notes |
|---|---|---|
| Water leak | `binary_sensor` (moisture) | On when `waterPresent` is true **or** an unresolved leak alarm is open (some L1 units only report the alarm). |
| Freeze risk | `binary_sensor` (cold) | On when temperature ≤ the threshold in options (default 40 °F). Derived; the API has no freeze flag. |
| Temperature | `sensor` (temperature) | The API reports °C; HA converts to your unit system. |
| Humidity | `sensor` (humidity) | Created only if the API returns humidity. |
| Battery | `sensor` (battery, diagnostic) | `batteryRemaining` %. |
| Battery | `binary_sensor` (battery, diagnostic) | Low battery, on below 15 %. |
| Connectivity | `binary_sensor` (connectivity, diagnostic) | Off when the cloud reports the detector offline. |
| Wi-Fi signal | `sensor` (dBm, diagnostic) | Disabled by default. |

While a detector is offline, its leak, freeze, temperature, humidity and battery
entities are **unavailable**, because an offline detector can return junk
readings. Connectivity stays available. If an API poll fails, every entity goes
unavailable until the next successful poll.

Each detector's device page in Home Assistant shows its MAC address as the
serial number, when the API reports one. HomeKit Bridge doesn't read device
serial numbers, so HomeKit still shows the entity ID there.

Detectors added to your account show up on the next poll, with no restart. A
detector that disappears from the account is removed after 3 consecutive polls
without it. You can also delete it by hand from its device page.

## Requirements

- Home Assistant 2026.10.4 or newer.
- A Honeywell Home developer account at <https://developer.honeywellhome.com>.
- My Home Assistant (`https://my.home-assistant.io`) set up to point at your
  instance. The first OAuth redirect will ask for your instance URL if it has
  not been set.

## Setup

### 1. Create a developer app

1. Sign in at <https://developer.honeywellhome.com> and open **My Apps → Create
   New App**.
2. Set the **Callback URL** to exactly:

   ```
   https://my.home-assistant.io/redirect/oauth
   ```

   It must match character for character: no trailing slash, and `https`.
3. Save the app. Copy its **Consumer Key** and **Consumer Secret**. New apps can
   take a while to become active.

### 2. Install the integration

**Marketplace (Home Assistant 2026.11 and newer):**

1. Go to **Settings → Marketplace** and select **Add from link** in the upper-right
   corner.
2. Under **GitHub link**, enter `https://github.com/W0GER/ha-resideo-leak` (or
   `W0GER/ha-resideo-leak`) and select **Add**. If you're asked for a **Type**,
   choose **Integration** and select **Add** again.

   Adding a repository from a link needs a GitHub connection. If you haven't
   connected GitHub yet, the Marketplace walks you through a GitHub device
   sign-in.
3. Open the repository's page, select **Install**, check the version and
   confirm.
4. Restart Home Assistant. A repair under **Settings → System → Repairs**
   reminds you and can restart for you.

The integration has been submitted to the Marketplace catalog
([hacs/default#16707](https://github.com/hacs/default/pull/16707)). Once it's
listed, you can find it by searching the Marketplace instead of adding the link.

**HACS (Home Assistant 2026.10):** HACS → ⋮ → *Custom repositories*. Add this
repository's URL with the category *Integration*, install **Resideo Leak
Detectors**, then restart Home Assistant.

**Manual:** copy `custom_components/resideo_leak/` into
`/config/custom_components/`, then restart Home Assistant.

**Updates:** the Marketplace checks repositories added from a link for new
releases every 48 hours. A new release shows up in **Settings** like other
updates; restart Home Assistant after updating.

### 3. Add Application Credentials

**Settings → Devices & services → ⋮ → Application Credentials → Add credential**

- Integration: *Resideo Leak Detectors*
- Name: anything you like
- Client ID: your **Consumer Key**
- Client Secret: your **Consumer Secret**

### 4. Add the integration

**Settings → Devices & services → Add integration → Resideo Leak Detectors.**
You are sent to Resideo to sign in. If asked, pick the **Resideo** app (not
First Alert). On the consent screen, make sure **both leak detectors are
selected/authorized**. Devices you do not authorize are invisible to the API.

### 5. Options (optional)

Open the integration's **Configure** dialog to set:

- **Polling interval** (minutes, default 5, range 2–60).
- **Freeze risk threshold** (°F, default 40).

Changing options reloads the integration.

## API notes

- Auth endpoints: `https://api.honeywellhome.com/oauth2/authorize` and
  `/oauth2/token`. Token requests use HTTP Basic auth with
  `consumerKey:consumerSecret`, the same way Home Assistant's core `lyric`
  integration does it.
- Access tokens are short-lived (about 30 minutes) and are refreshed
  automatically. The integration saves a refresh token when the server issues
  a new one.
- If the refresh token is rejected, Home Assistant shows a **re-authenticate**
  prompt. A 401 on a data call forces one token refresh first.
- Each poll makes **1 + (number of detectors)** requests: `GET /v2/locations`
  for discovery, plus `GET /v2/devices/waterLeakDetectors/{id}` per detector.
  If a detail request fails, the integration uses the copy embedded in the
  locations response.
- Honeywell does not publish exact rate limits. The defaults (2 detectors every
  5 minutes, about 36 requests/hour) are deliberately conservative.
- On HTTP 429 the integration logs a warning and waits for the server's
  `Retry-After`, or 15 minutes if the header is missing.

## Troubleshooting

| Symptom | Fix |
|---|---|
| "The integration requires application credentials" | Do step 3 first. |
| Resideo shows a redirect / callback error | The app's Callback URL must be exactly `https://my.home-assistant.io/redirect/oauth`. |
| "Invalid state. Is My Home Assistant configured…" | Set your instance URL at <https://my.home-assistant.io>. |
| Integration loads but no detectors | Re-run sign-in and authorize the detectors on the consent screen. Check that they appear in the Resideo app. |
| "Authentication expired" repair | Click **Re-authenticate** and sign in again (the refresh token expired or was revoked). |
| Rate limit warnings in the log | Increase the polling interval. |
| Leak sensor stays off during a real leak | Check the sensor's `water_present`, `leak_alarm` and `alarms` attributes and download diagnostics. Please open an issue with them. |

Debug logging:

```yaml
logger:
  logs:
    custom_components.resideo_leak: debug
```

Tokens and secrets are never logged.

## Diagnostics

**Device/Integration page → ⋮ → Download diagnostics.** The download contains
the raw API data per detector. Access token, refresh token, client secret, MAC
address and address fields are redacted.

## Development

```bash
uv sync --group dev
uv run ruff check . && uv run ruff format --check .
uv run pytest
# After editing strings.json:
uv run python scripts/gen_translations.py
```

CI runs lint, tests, hassfest and HACS validation on every PR and push to `main`.

### Commits and releases

This repo uses [Conventional Commits](https://www.conventionalcommits.org/).
PRs are squash-merged, and the PR title (checked by CI) becomes the commit message:

- `fix: …` → patch release
- `feat: …` → patch release while below 1.0.0, minor release afterwards
- `feat!: …` or a `BREAKING CHANGE:` footer → minor release while below 1.0.0, major release afterwards
- `chore:`, `docs:`, `test:`, `ci:`, `refactor:` → no release

[release-please](https://github.com/googleapis/release-please) keeps a release PR open.
That PR bumps `manifest.json` and `version.txt`, and updates `CHANGELOG.md`.
Merging it tags `vX.Y.Z` and publishes the GitHub release that the Marketplace picks up.
Never edit versions by hand.

## License

MIT
