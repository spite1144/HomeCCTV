# HomeCCTV

Cloud CCTV recorder for Tapo cameras using Azure VM and Google Drive.

## What this project does

- Records RTSP stream continuously.
- Splits video into 5-minute MP4 files.
- Uses Thailand timezone for folders and filenames.
- Uploads completed files to Google Drive with rclone.
- Deletes local files only after successful upload.
- Retries failed uploads automatically on the next run.
- Deletes Google Drive files older than 7 days.
- Keeps camera credentials outside source code.

## Architecture

```text
Tapo C220
  -> AIS THDDNS + Router Port Forward
  -> Azure VM Ubuntu Server
  -> FFmpeg segment recording
  -> rclone upload to Google Drive
  -> retention cleanup after 7 days
```

## Server recommendation

- Ubuntu Server 24.04 LTS
- Azure VM Standard_B2ats_v2 or similar
- 64 GB disk is acceptable as temporary buffer

## Directory layout on server

```text
/opt/homecctv          application code
/etc/homecctv          config and secrets
/recordings            temporary video buffer
```

## Google Drive output layout

```text
CCTV/
  tapo-c220/
    2026-05-25/
      tapo-c220_2026-05-25_20-00-00_TH.mp4
      tapo-c220_2026-05-25_20-05-00_TH.mp4
```

## Files in this repository

```text
src/recorder.py        starts FFmpeg and records 5-minute segments
src/uploader.py        uploads completed files then deletes local copy
src/retention.py       deletes Google Drive files older than retention_days
config.example.json    sample config
secrets.env.example    sample secrets file
scripts/install.sh     Ubuntu installation helper
scripts/check.sh       quick health check
systemd/homecctv-recorder.service
crontab.example        upload and retention schedule
```

## Setup

Read `docs/SETUP.md` and follow each step.

## Security notes

Do not commit `/etc/homecctv/secrets.env`, rclone tokens, or real RTSP URLs with passwords.

THDDNS solves changing home IP. It does not secure RTSP. Use strong camera passwords and random external ports. Move to VPN/Tailscale later if possible.
