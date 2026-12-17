# MyTube Android App

**MyTube Media Server (backend):** [GitHub repository](https://github.com/madhur9066/MediaServer)

MyTube is a mobile video-player client for a self-hosted MyTube media server. It connects to a configured server, signs in with a MyTube account, browses video folders and playlists, and streams or downloads videos to the device.

The Android app is built with **Python**, **Flet**, and **flet-video**. It is a client application: the video library, user accounts, folder permissions, watch-progress records, and server-side media operations are provided by the MyTube server.

## Features

### Library browsing
- Browse videos provided by the configured MyTube server.
- Browse top-level folders as playlists and navigate nested folders.
- Search and sort video listings using the available sort modes.
- View playlist cards, including video counts and available cover thumbnails.
- Mark videos as favorites. Favorites are stored locally on the device as a virtual playlist.
- Cache the most recent Home listing so the app can display it quickly on a later launch.

### Video playback
- Stream videos directly from the MyTube server.
- Use the server's authenticated session cookie when requesting video streams.
- Resume playback using saved progress returned by the server.
- Periodically save playback progress to the server while watching.
- Play the next or previous item in the current queue.
- Shuffle the queue.
- Repeat the current video or the whole playlist.
- Seek using the playback seek bar and skip backward or forward by 10 seconds.
- Adjust playback speed.
- Change video fit mode (fit, stretch, zoom, fit width, or fit height).
- Control screen rotation or lock it to portrait/landscape.
- Toggle subtitles.
- Switch to an audio-only presentation while playback continues.
- Use a sleep timer.
- Pause playback when the app detects that connected headphones or Bluetooth audio has disconnected (where platform audio-route detection is available).
- Support a mini-player experience when navigating away from the watch screen.

### Downloads
- Download videos from the server to the device.
- Choose a download folder where the platform permits folder selection.
- Use the app's own storage directory as the default download location.
- View and manage downloads from the Downloads screen.

### Server and connection settings
- Start with Local and Public server entries, which can be edited, removed, or restored.
- Add multiple server addresses and switch between them.
- Configure the server host, port, and whether to use HTTPS.
- Test a server connection from Settings.
- Install a server certificate or certificate-authority certificate (`.crt`, `.pem`, or `.cer`) for HTTPS connections.
- Remove an uploaded certificate and return to the remaining certificate trust configuration.
- Save login details on the device when the Save login option is enabled.

### Account and administration
The app exposes the account and administration features supported by the connected server:
- Sign in and sign out.
- Change the signed-in user's password.
- Admin user management.
- Create users and assign viewer/operator roles.
- Edit a user's folder access.
- Reset a user's password and delete users.
- Create, edit, and delete groups.
- View server statistics and choose which folders are included in the statistics.

The server enforces authorization. The app's available actions depend on the signed-in account's role and permissions.

### Appearance and performance
- Dark and light themes.
- Theme choice saved locally on the device.
- Responsive Flet layouts for mobile and desktop form factors.
- Thumbnail fetching in a background thread pool.
- Bounded in-memory and on-disk thumbnail caches.
- App lifecycle handling that pauses thumbnail fetching while the app is hidden.
- Persistent app data for preferences, certificate files, downloads, and thumbnail/list caches.

## Architecture

```text
Android / Desktop client
        |
        | Flet UI
        | Python application
        | flet-video playback component
        |
        | HTTPS or HTTP requests
        v
MyTube server
        |
        +-- Authentication and session cookie
        +-- Video and folder APIs
        +-- Video streaming endpoint
        +-- Watch-progress API
        +-- User, group and folder-access APIs
        +-- Statistics API
        |
        v
Server media library and database
```

The client does not contain the media library or server database. It requests data from the MyTube server and stores selected client-side settings and caches locally.

## Technology

- Python 3.10+
- Flet 1.1.4
- flet-video 1.1.4
- Requests 2.34.2
- PyJNIus for Android integration
- Android packaging through Flet's Flutter-based build process

## Project structure

```text
mytube/
├── pyproject.toml
├── requirements.txt
└── src/
    ├── main.py
    ├── pyproject.toml
    ├── requirements.txt
    ├── assets/
    │   ├── icon.png
    │   └── server.crt
    └── app/
        ├── app.py
        ├── audio_route.py
        ├── constants.py
        ├── context.py
        ├── dialogs.py
        ├── downloads.py
        ├── listcache.py
        ├── lucide.py
        ├── mini_player.py
        ├── models.py
        ├── navigation.py
        ├── theme.py
        ├── thumbs.py
        ├── uploads.py
        ├── utils.py
        ├── widgets.py
        └── views/
            ├── browse.py
            ├── downloads_view.py
            ├── login.py
            ├── playlists.py
            ├── settings.py
            ├── stats.py
            ├── users.py
            └── watch.py
```

### Main modules

| Module | Responsibility |
|---|---|
| `main.py` | Starts the Flet application. |
| `app/app.py` | Initializes the page, preferences, lifecycle callbacks, and initial screen. |
| `app/context.py` | Holds application/session context, server configuration, preferences, and API access. |
| `app/constants.py` | Default server entries, theme palette, cache locations, and player settings. |
| `app/navigation.py` | Screen navigation and navigation-bar behavior. |
| `app/models.py` | Helpers for interpreting video and folder data returned by the server. |
| `app/downloads.py` | Video download and download-folder operations. |
| `app/thumbs.py` | Thumbnail loading and cache management. |
| `app/listcache.py` | Caches the last Home listing. |
| `app/audio_route.py` | Audio-route/headphone detection helpers. |
| `app/mini_player.py` | Mini-player state and presentation. |
| `app/views/login.py` | Login screen. |
| `app/views/browse.py` | Main video browsing screen. |
| `app/views/playlists.py` | Playlist/folder browsing screen. |
| `app/views/watch.py` | Video player and playback controls. |
| `app/views/downloads_view.py` | Download list and download actions. |
| `app/views/settings.py` | Server, HTTPS, certificate, download, appearance, and account settings. |
| `app/views/users.py` | User, group, and folder-access administration. |
| `app/views/stats.py` | Server statistics screen. |

## Requirements

### Development machine

- Python 3.10 or newer.
- pip.
- A supported operating system for Flet development (Linux, macOS, or Windows).
- Internet access to install Python and Android build dependencies.
- Android SDK/Flutter build dependencies as required by the Flet Android build environment.

### Android device

- Android device compatible with the APK's configured minimum SDK.
- Network connectivity to the MyTube server.
- A valid MyTube user account.
- For HTTPS servers using a private/self-signed certificate, the matching server or CA certificate must be installed in the app Settings unless the certificate is already trusted by the device.

## Server configuration

The app has editable default server entries in `src/app/constants.py`.

The current source contains these initial values:

```python
DEFAULT_SERVERS = [
    {"name": "Local", "host": "<IPv4>", "port": "8443"},
    {"name": "Public", "host": "[<IPv6>]", "port": "8443"},
]
```

These are project-specific example values from this source tree, not universal MyTube addresses. Before building an APK for another environment, edit them to the hostnames/IP addresses and ports reachable by the intended devices.

For IPv6 literal addresses, include square brackets in the host field when the application constructs URLs, as shown in the configured Public entry.

The first server selected on a fresh install is the Local entry. Users can change this in **Settings → Server**.

### Configure a server in the app

1. Open MyTube.
2. Open Settings.
3. Select a server from the server dropdown.
4. To add a server, choose **Add as new** and enter a name, host/IP, and port.
5. To edit a saved entry, choose it and select **Update**.
6. Select whether the server uses HTTPS.
7. Use **Test connection** to check connectivity.
8. Save the settings.
9. Return to the login screen and sign in with the MyTube server account.

The client expects the connected server to provide the API endpoints used by the application, including video/folder listing, authentication, streaming, progress, downloads, users/groups, and statistics endpoints.

## Install Python dependencies

From the project root:

```bash
cd mytube

python3 -m venv .venv
source .venv/bin/activate

python -m pip install --upgrade pip
pip install -r requirements.txt
```

The root `requirements.txt` pins the Flet dependencies and includes PyJNIus for Android integration.

Windows PowerShell:

```powershell
cd mytube

py -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
pip install -r requirements.txt
```

## Run the app during development

The Flet entry point is `src/main.py`. The project configuration sets the Flet app path to `src`.

From the project root:

```bash
flet run
```

If needed, run the entry point explicitly:

```bash
flet run src/main.py
```

The app connects to the configured MyTube server. Running the client does not start the server.

## Build the Android APK

The project uses Flet 1.1.4 and `flet-video` 1.1.4.

### 1. Prepare the environment

```bash
cd mytube

python3 -m venv .venv
source .venv/bin/activate

python -m pip install --upgrade pip
pip install -r requirements.txt
```

Make sure the Flet Android build prerequisites are installed and that the build environment can download or access the required Android/Flutter components.

### 2. Review application identity

The project currently declares:

```toml
[project]
name = "mytube"
version = "0.1.0"
description = "MyTube network video player"
requires-python = ">=3.10"

[tool.flet]
org = "com.hearth"
product = "MyTube"
company = "MyTube"

[tool.flet.app]
path = "src"

[tool.flet.android]
split_per_abi = true
dependencies = ["pyjnius"]
```

The Android application identifier is based on the Flet organization/product configuration. Keep the identity stable for upgrades to an already-installed app. Changing the package identity can cause Android to treat a build as a different app.

### 3. Build

```bash
flet build apk
```

The project enables split APKs per ABI (`split_per_abi = true`). The build may therefore produce multiple APK files for different Android CPU architectures.

### 4. Locate the APK files

After a successful build, inspect the generated output:

```bash
find build -type f -name "*.apk"
```

Copy the APK suitable for the target device to a convenient location:

```bash
mkdir -p dist
find build -type f -name "*.apk" -exec cp -v {} dist/ \;
```

Review the files in `dist/` before distributing them. When split APKs are generated, select the matching ABI or provide the appropriate installation set for the target device.

### 5. Install using ADB

With USB debugging enabled and ADB installed:

```bash
adb devices
adb install -r path/to/mytube.apk
```

If the build generated multiple split APKs, do not assume a single arbitrary split is sufficient. Use the correct APK set for the target ABI.

You can also transfer the APK to the Android device and install it manually. Android may ask you to allow installation from that source.

## Client-side storage

The app uses Flet app storage when available. Otherwise, it falls back to a `.videos_client` directory under the user's home directory.

The source defines these client-side storage locations:

| Data | Purpose |
|---|---|
| `theme.txt` | Stores the selected light/dark theme. |
| `certs/` | Stores an uploaded server certificate. |
| `thumb_cache/` | Stores downloaded video thumbnails. |
| `downloads/` | Default location for downloaded videos. |
| `list_cache/` | Stores the last Home listing for faster startup. |

The exact physical storage location is controlled by the platform and Flet's `FLET_APP_STORAGE_DATA` value. Do not assume the path is identical on Android, desktop, and web.

Favorites and other app preferences are stored through the app's preferences/configuration mechanism. Login details are retained only when **Save login** is enabled.

### Clear cache or reset the app

Clearing app data through Android settings can remove saved server settings, login preferences, uploaded certificates, favorites, thumbnails, and downloaded files. Back up any downloads you want to keep before clearing app data.

## HTTPS and certificates

The app has a **Use HTTPS (secure)** setting and supports uploading a certificate file from Settings.

Accepted certificate file extensions are:

- `.crt`
- `.pem`
- `.cer`

Use the server's certificate or, preferably, the certificate authority certificate that signed the server certificate.

### Recommended setup

1. Configure the MyTube server with a valid TLS certificate.
2. Make sure the certificate's subject alternative name matches the hostname used by the app.
3. If using a private CA, install the CA certificate in MyTube Settings.
4. Enable **Use HTTPS (secure)**.
5. Run **Test connection**.
6. Sign in after the connection test succeeds.

Do not distribute private TLS keys inside the mobile app. The app should contain only public certificates or CA certificates needed to verify the server.

The repository currently includes `src/assets/server.crt` as the built-in certificate path. Confirm that this certificate is the correct public certificate/CA for the server before distributing the APK. Replace it if it is environment-specific or expired. Never package `server.key` or another private key in the APK.

## Playback behavior and performance

- The app uses `flet-video` for playback.
- The player is configured with network caching and read-ahead options in `PLAYER_MPV`.
- The source configures a six-worker thread pool for background thumbnail work.
- The thumbnail cache has an in-memory limit and a disk-size limit.
- The watch screen limits the active playback queue to a bounded number of entries to avoid loading an excessively large playlist at once.
- Playback progress is sent to the server periodically and can be used to resume a video later.

If playback stutters on a particular device or network, first test the same video on the server's local network, then test the remote connection. Network bandwidth, Wi-Fi/mobile signal, server upload speed, codec compatibility, and device decoding capability can all affect playback.

## Troubleshooting

### App opens but cannot connect to the server

- Confirm the server is running.
- Confirm the host/IP and port are correct.
- Confirm the phone can reach the server over the selected network.
- Check whether the server is reachable from the phone's browser.
- Check that the HTTPS switch matches the server URL.
- Use **Test connection** in Settings.
- If using IPv6, confirm the mobile network provides IPv6 connectivity and that the server's IPv6 firewall permits the port.

### HTTPS certificate error

- Confirm the certificate is valid and not expired.
- Confirm the certificate matches the hostname/IP used in the server setting.
- Upload the server or CA certificate in Settings.
- Ensure the certificate file is PEM-encoded and uses one of the accepted extensions.
- Test the connection again after saving.

### Login fails

- Confirm the username and password work on the MyTube web application.
- Confirm the account has not been disabled or removed.
- Confirm the app is connected to the intended server.
- Check the server logs for authentication errors.
- If a password was changed, sign in again with the new password.

### Video list is empty

- Confirm the server has indexed videos.
- Confirm the account has permission to view the relevant folders.
- Try refreshing/reloading the list.
- Check server API and application logs.

### Video does not play

- Confirm the video plays in the MyTube web interface.
- Check that the server's streaming endpoint is reachable from the device.
- Try another video to determine whether the issue is file-specific.
- Check codec support and the device's available decoding capability.
- Test over a faster or more stable network.

### Downloads fail or are not visible

- Confirm sufficient free storage on the device.
- Check the selected download folder and its permissions.
- Keep the app open while testing if the platform restricts background work.
- Review the Downloads screen and any displayed error.
- Try resetting the download folder to the app's own storage directory.

### Saved login does not work

- Disable and re-enable **Save login**.
- Sign in again.
- If the server password changed, update the saved login by signing in with the new password.
- Clear app data only as a last resort because this can remove downloads and local preferences.

## Security recommendations

- Use HTTPS whenever the app connects beyond a trusted private network.
- Use a valid TLS certificate and keep its private key only on the server.
- Do not commit credentials, access tokens, or private keys to source control.
- Use individual MyTube accounts rather than sharing an administrator account.
- Grant operators access only to the folders they need.
- Use strong passwords.
- Prefer VPN access for private remote use rather than exposing the media server directly to the public internet.
- Review the default server addresses and built-in certificate before publishing or sharing an APK.

## Updating the app

1. Pull or copy the latest source.
2. Review changes to dependencies and the Flet configuration.
3. Keep the same Android application identity for an in-place upgrade.
4. Increase the app version according to your release process.
5. Build a new APK:

```bash
flet build apk
```

6. Install the new build over the old one:

```bash
adb install -r path/to/new-mytube.apk
```

A change to the Android package identity may result in a separate installation rather than an upgrade.

## Known project configuration

The uploaded project currently specifies:

- Project name: `mytube`
- Project version: `0.1.0`
- Product name: `MyTube`
- Organization: `com.hearth`
- Python requirement: `>=3.10`
- Flet: `1.1.4`
- flet-video: `1.1.4`
- Requests: `2.34.2`
- Android split-per-ABI builds: enabled
- Android dependency: `pyjnius`

The server addresses in `constants.py` are environment-specific defaults and should be reviewed before making a release for other users.

## License

No license file or license declaration was included in the supplied project archive. Add a `LICENSE` file before publishing the app as open source or granting others permission to reuse, modify, or redistribute it.
