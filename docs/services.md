# Services Runbook

Quick reference for what's running, where credentials live, and the manual
setup steps that aren't (yet) in Ansible. If you're rebuilding from scratch
and `/mnt/backup_pool/_docker_data/` is intact, skip most of this — see the
"Disaster Recovery from Backup" section in the main README.

## Vault layout

All secrets live in vault-encrypted files. Edit with:

```bash
ansible-vault edit host_vars/tentomon/secret.yml
ansible-vault edit host_vars/andromon/secret.yml
```

Pull a value out for one-off use:

```bash
ansible -m debug -a "var=<key>" <host>
```

## URLs

### Public (Cloudflare CNAME → ddns.batjaa.site)

| URL | Service |
|-----|---------|
| `plex.batjaa.site` | Plex |
| `jellyfin.batjaa.site` | Jellyfin |
| `nextcloud.batjaa.site` | Nextcloud |
| `photos.batjaa.site` | PhotoPrism |
| `request.batjaa.site` | Seerr (friend-facing request UI; successor to Overseerr/Jellyseerr) |
| `suvd.batjaa.site` | Suvd workspace (Webtop desktop, form login) |

### Internal-only (Pi-hole local DNS, no Cloudflare CNAME)

| URL | Service |
|-----|---------|
| `hass.batjaa.site` | Home Assistant |
| `grafana.batjaa.site` | Grafana |
| `stash.batjaa.site` | Stash |
| `prowlarr.batjaa.site` | Prowlarr |
| `radarr.batjaa.site` | Radarr |
| `sonarr.batjaa.site` | Sonarr |
| `whisparr.batjaa.site` | Whisparr |
| `sabnzbd.batjaa.site` | SABnzbd |
| `bazarr.batjaa.site` | Bazarr |

## Networking facts

- ZenWifi forwards public `:443/tcp` → `192.168.50.20:443` (SWAG)
- SWAG terminates SSL and routes by hostname to each container's port on
  `127.0.0.1:<port>`
- Containers see `/mnt/storage` as `/storage` (so `radarr`, `sonarr`,
  `whisparr`, `sabnzbd`, `plex`, `jellyfin` all work with hardlinks)
- Tailscale "split DNS" sends `home.local` and `batjaa.site` queries to
  `192.168.50.10` (Pi-hole) so internal browsers resolve correctly

## Order of operations on a fresh build

1. Bootstrap tentomon (README §"Disaster Recovery — tentomon")
2. Bootstrap andromon (README §"Disaster Recovery — andromon")
3. Storage role: `data` → `backups` (with `confirm_storage_wipe: true`)
   → `pool` → `mover` → `backup` → `health`
4. **If you have a `_docker_data` backup**, restore it now (see DR section
   in README) and skip step 5
5. Manual configuration of each service below
6. Verify Cloudflare/Pi-hole DNS (`ansible-playbook ... --tags=cloudflare-dns,pihole`)
7. Verify SWAG cert is fresh and proxy-confs are loaded

---

## Tentomon services

### Pi-hole — `http://pihole.home.local/admin`

**Auth:** `pihole_password` in `host_vars/tentomon/secret.yml`

**Auto-configured:**
- Listening mode (LAN-wide via `FTLCONF_dns_listeningMode=ALL`)
- Local DNS records from `pihole_local_dns` and `pihole_split_dns` in vars
- Upstream resolvers (default Cloudflare/Quad9)

**Manual:**
- Make sure ZenWifi DHCP is pointing clients here as primary DNS
  (`192.168.50.10`) and no public secondary resolver. Public fallback DNS can
  win the resolver race with NXDOMAIN for internal-only names such as
  `whisparr.batjaa.site`.
- After adding a new local/split DNS record, flush DNS and renew the client
  DHCP lease before browser testing. On macOS:
  `sudo dscacheutil -flushcache && sudo killall -HUP mDNSResponder`, then
  restart the browser or reconnect the network interface.
- Enable Tailscale split DNS (admin.tailscale.com → DNS) for `home.local`
  and `batjaa.site` → `192.168.50.10`

### Cloudflare DDNS

**Auth:** `cloudflare_dns_token` in `host_vars/tentomon/secret.yml`

**Auto-configured:** `favonia/cloudflare-ddns:1.17.0` updates the IPv4 A record
for `ddns.batjaa.site` at startup and every five minutes. It replaces the archived
`oznu/cloudflare-ddns` image while keeping the `cloudflare-ddns` container name,
Ansible role/tag, and `enable_cloudflare_ddns` flag. Service CNAMEs remain intact.

The updater uses `CLOUDFLARE_API_TOKEN` from the existing vault token and runs
without root, writable container storage, or Linux capabilities. IPv6 discovery
is disabled (`IP6_PROVIDER=none`), existing record TTL/proxy settings are retained,
and `DELETE_ON_STOP=false` preserves DNS when the container stops.

Change the pinned image, managed names, or schedule via `cloudflare_ddns_image`,
`cloudflare_ddns_domains`, and `cloudflare_ddns_update_cron`, then deploy:

```bash
ansible-playbook main.yml -l tentomon --tags cloudflare-ddns
```

This service is stateless. For an emergency rollback, restore the previous role
from Git and rerun the same tag; its vault token and old local Docker image are
retained. Verify the Cloudflare A record and public resolution after either path.

**Manual:** none. The Cloudflare token must have `Zone.DNS:Edit` on the
`batjaa.site` zone. Generate at
https://dash.cloudflare.com/profile/api-tokens.

### Cloudflare DNS records

**Auth:** same `cloudflare_dns_token`.

**Auto-configured:** every entry in `cloudflare_records:` becomes (or
updates) the matching record. Subdomains all CNAME to `ddns.batjaa.site`,
**proxied: false** (Plex etc. break behind Cloudflare's proxy).

---

## Homeserver — base

### SWAG — reverse proxy

**Auth (cert renewal):** `cloudflare_dns_token` (same as DDNS) — used for
DNS-01 wildcard cert challenge. Lives in
`host_vars/andromon/secret.yml`.

**Auto-configured:** wildcard cert for `*.batjaa.site`, all proxy-confs in
`roles/network/swag/templates/proxy-confs/`.

**Manual:** make sure router forwards `:443/tcp` to `192.168.50.20`.

### Home Assistant — `https://hass.batjaa.site`

**Auth:** created during Home Assistant onboarding and stored under
`/opt/docker/data/homeassistant/config`.

**Auto-configured:**
- Official `ghcr.io/home-assistant/home-assistant:stable` container
- Host networking on `andromon` for LAN discovery, Bluetooth/D-Bus, and
  Google local fulfillment
- Reverse proxy through SWAG at `hass.batjaa.site`
- Config seed includes `http.use_x_forwarded_for` and trusted proxy
  settings for SWAG when starting from an empty config dir

**Manual:**
- Complete the first-run onboarding if there is no existing config.
- Preferred Google Home path: subscribe/sign in to Home Assistant Cloud,
  enable Google Assistant under Settings → Voice assistants, and expose only
  the entities you want Google Home to control.
- Manual Google Assistant setup is possible, but requires making
  `hass.batjaa.site` publicly resolvable via Cloudflare and configuring the
  Google Home Developer Console.
- The role preserves existing config by default. To start over intentionally,
  run the tag once with `-e homeassistant_reset_config=true`.

### Postmark (SMTP relay)

**Auth:** `email_postmark_token` in `host_vars/andromon/secret.yml`.

**Manual:**
1. Sign up at https://postmarkapp.com (free tier 100 emails/month)
2. Verify a sender signature for `batjaa0615@gmail.com` (click email link)
3. Copy the **Server API Token** from the server's "API Tokens" tab
4. Paste into vault as `email_postmark_token`

Used by smartd for drive failure alerts and Let's Encrypt for cert
expiry notices.

---

## Storage

See `docs/storage-ansible-requirements.md` for the full design. Quick
facts:

- Drive identity is **pinned by serial** in `host_vars/andromon/vars.yml`
  under `storage_drives`. UUIDs are also pinned and survive reformatting
  via `mkfs.btrfs -U`.
- Pre-flight: `roles/filesystems/storage/files/verify-readiness.sh` reads
  drives by serial, asserts size/model/UUID match, checks SMART. Run it
  before any destructive op.
- Every nightly backup writes `/mnt/backup_pool/_docker_data/` via the
  rsync helper in `backup-storage.sh`. That's what makes service-config
  recovery painless.

---

## Media stack

### Plex — `https://plex.batjaa.site`

**Auth:** `plex_claim_token` (one-time, from https://www.plex.tv/claim/)
in `host_vars/andromon/secret.yml`. Gets the server registered to your
Plex account on first start; not needed afterward.

**Manual setup if `_docker_data` was lost:**
- Sign in with your Plex account
- Add **Movies** library → Folder: `/movies`
- Add **TV Shows** library → Folder: `/tv`
- Add **Music** library → Folder: `/music`
- Settings → Network → **Custom server access URLs**:
  `https://plex.batjaa.site:443`
- Settings → Remote Access → manually specify public port: `443`

### Jellyfin — `https://jellyfin.batjaa.site`

**Auth:** the admin user is created in the first-run wizard. The
`jellyfin_api_key` in `host_vars/andromon/secret.yml` authorizes upgrade preflight,
QSV configuration, and library scans. Jellyfin 12 requires the modern
`Authorization: MediaBrowser Token="..."` header used by the role.

**Managed release:** `jellyfin_image` pins LinuxServer Jellyfin 12.0. To deploy:

```bash
ansible-playbook main.yml -l andromon --tags jellyfin
```

Before changing the image, the role checks playback, users, and plugin readiness,
pulls the image, and archives the complete stopped configuration under
`/opt/docker/data/jellyfin-upgrade-backups/`. It normalizes the legacy nullable
encoder preset for v12, preserves the rest of the encoding settings, waits for
`Healthy`, and requests the required full library scan once. Routine reruns do
not restart Jellyfin or rescan the library.

Rollback requires restoring the complete pre-upgrade configuration archive and
the previous image recorded beside it. An older image alone cannot undo the
v12 database migrations.

**Manual setup if `_docker_data` was lost:**
- First-run wizard (admin user, libraries Movies → `/media/Movies`, TV →
  `/media/TV`)
- Disable automatic UPnP port mapping (SWAG handles ingress)

### Stash — `https://stash.batjaa.site`

**Auto-configured by Ansible:**
- Official `stashapp/stash` container on `127.0.0.1:9999`
- Internal-only SWAG vhost at `stash.batjaa.site`
- Seeded `config.yml` under `/opt/docker/data/stash/config`
- Library paths:
  - `/mnt/storage/Media/Whisparr` mounted as `/data`
  - `/mnt/storage/usenet/complete/whisparr` mounted read-only as
    `/downloads/whisparr` for manual/direct grabs that Whisparr cannot import
- Stash GraphQL config is converged by Ansible, including `OSHASH` video
  naming/fingerprints and the configured library paths
- `stash-scan.timer` cleans missing entries, scans the library paths, and
  generates scene cover thumbnails every 15 minutes
- Generated previews, blobs, metadata, cache, and SQLite DB live under
  `/opt/docker/data/stash`

Stash is intentionally separate from Plex/Jellyfin. It sees the Whisparr
library plus the Whisparr SAB completed-download inbox, and is the browser/player
for that media. Metadata-provider credentials and optional Stash login/password
are managed in Stash itself.
- Per-friend accounts: Dashboard → Users → Add (no email signup)

### Nextcloud — `https://nextcloud.batjaa.site`

**Auth (in vault):**
- `nextcloud_admin_user` (e.g. `batjaa`)
- `nextcloud_admin_password`
- `nextcloud_db_root_password`
- `nextcloud_db_password`

**Auto-configured:** first start uses the admin user/password env vars to
auto-install. Trusted domains include `nextcloud.batjaa.site` and
`nextcloud.home.local`.

**Notes:**
- User data is at `/opt/docker/data/nextcloud-data` (NOT mergerfs — see
  commit history for why)
- File-drop sharing for friends: Files → folder → Share icon → Share
  link → "..." → File drop (upload only)

### PhotoPrism — `https://photos.batjaa.site`

**Auth (in vault):**
- `photoprism_admin_user`
- `photoprism_admin_password`
- `photoprism_db_root_password`
- `photoprism_db_password`

**Manual:**
- After first index, photos classified as NSFW are auto-marked Private.
  Settings → Library → Show Private to review.
- Daily index runs at 01:30 (cron); first index is hours-long for the
  initial photo set.

---

## *arr stack — usenet pipeline

We use **Newshosting** (provider) + **NZBGeek** (indexer). No VPN — usenet
is single-provider SSL.

### SABnzbd — `https://sabnzbd.batjaa.site`

**Auto-configured by Ansible:**
- API key is pinned from vault (`sabnzbd_api_key`)
- Categories are converged through the SABnzbd API from `sabnzbd_categories`
  (`movies`, `tv`, `whisparr`)

**Manual setup if `_docker_data` was lost and vault keys are missing:**
- First-run wizard sets API key — copy it into vault as `sabnzbd_api_key`
- Config → Servers → add Newshosting:
  - Host `news.newshosting.com`, Port `563` (SSL), 30 connections
  - User/pass from your Newshosting account
- Config → General → host_whitelist already includes
  `sabnzbd.batjaa.site` (Ansible writes this)

### Prowlarr — `https://prowlarr.batjaa.site`

**Manual setup if `_docker_data` was lost:**
- First-run: Forms login (set username/password)
- Indexers → Add → NZBGeek (paste your NZBGeek API key)
- Settings → Apps → add Radarr (`http://radarr:7878`, paste Radarr API key)
- Settings → Apps → add Sonarr (`http://sonarr:8989`, paste Sonarr API key)
- Settings → Download Clients → add SABnzbd
  (`http://sabnzbd:8080`, paste SAB API key, category `movies`)
- Click Apps → Sync App Indexers (pushes indexer config to all *arr apps)

The Ansible role assigns NZBFinder to a managed `Interactive only` application
profile. This disables RSS and automatic searches for NZBFinder in every synced
*arr app while preserving manual interactive searches. NZBFinder sometimes
omits IMDb/TMDb IDs from Newznab results, which can otherwise make Radarr accept
an unrelated movie with the same title and year.

### Radarr — `https://radarr.batjaa.site`

**Manual setup if `_docker_data` was lost:**
- First-run: Forms login
- Settings → Media Management → Root Folders → `/storage/Media/Movies`
- Settings → Download Clients → SABnzbd (`sabnzbd:8080`, category `movies`)
- Settings → Connect → Plex Media Server: host `192.168.50.20`, port
  `32400`, paste Plex token (Settings → Account → "X-Plex-Token" in URL
  of any settings page)
- Settings → Connect → Jellyfin: `192.168.50.20:8096`, Jellyfin API key
- Quality profile: HD-1080p (or larger if you have the storage budget)

### Sonarr — `https://sonarr.batjaa.site`

Same shape as Radarr but for TV.

- Root folder: `/storage/Media/TV`
- Download client category: `tv`
- Quality profile: HD-1080p
- Same Plex/Jellyfin connect entries

### Whisparr — `https://whisparr.batjaa.site`

Same shape as Radarr/Sonarr, using the existing Prowlarr + SABnzbd pipeline.
Ansible reads Whisparr's generated API key from `config.xml`, then uses APIs to
configure:

- Root folder: `/storage/Media/Whisparr`
- Download client: SABnzbd at `sabnzbd:8080`, category `whisparr`
- Prowlarr app: `http://whisparr:6969`, API key from Settings → General
- Prowlarr indexer sync categories: `6000`, `6010`, `6020`, `6030`,
  `6040`, `6045`, `6050`, `6060`, `6070`, `6080`, `6090`
- Prowlarr direct-grab SABnzbd mapped category: all `XXX/*` categories,
  including `XXX/Other` (`6070`), map to SAB category `whisparr`
- Search terms: title-only, studio+date, studio+code, and studio+title are
  converged by Ansible. Title-only is needed for indexer releases that only
  publish the scene code/title without the studio prefix.

### Bazarr — `https://bazarr.batjaa.site`

**Manual setup:**
- Settings → Languages → add language profile `English`
- Settings → Radarr → host `radarr`, port `7878`, API key
- Settings → Sonarr → host `sonarr`, port `8989`, API key
- Settings → Providers → add OpenSubtitles.com (free signup) and any
  others you want

### Seerr — `https://request.batjaa.site` (public)

Successor to Overseerr + Jellyseerr (unified). Image:
`ghcr.io/seerr-team/seerr:latest`. Auto-migrates from an existing
Overseerr config dir on first start.

**Auto-configured by Ansible (role API tasks, need `seerr_api_key` in vault):**
- Plex libraries enabled (Movies + TV Shows) — required or availability-sync
  has nothing to scan and every request stays "processing" forever
- Radarr/Sonarr availability scans (`syncEnabled`)
- `applicationUrl`, `trustProxy`, `csrfProtection`
- Email notifications via Postmark from `alerts@batjaa.site`

Role gotchas (cost a debugging session, don't rediscover):
- `GET /settings/plex/library?sync=true` rediscovers libraries but **resets
  their enabled flags** — only call it when the library list is empty
- `PUT /settings/{radarr,sonarr}/:id` rejects bodies containing the
  read-only `id` field (400)
- `seerr_api_key` in the vault must match `main.apiKey` in
  `/opt/docker/data/seerr/settings.json` — Seerr regenerates it on
  migrations; a stale key 403s every role task

**Manual setup if `_docker_data` was lost:**
- Sign in with your Plex (and/or Jellyfin) account → it auto-discovers
- Settings → Services → Radarr: host `radarr`, port `7878`, API key,
  quality profile, root folder `/storage/Media/Movies`, external URL
  `https://radarr.batjaa.site`
- Settings → Services → Sonarr: host `sonarr`, port `8989`, API key,
  root folder `/storage/Media/TV`
- Settings → Users → Default Permissions: tick "Auto-Approve" if you
  want friends' requests to skip your inbox
- Copy the regenerated API key into the vault (`seerr_api_key`), then
  re-run `--tags seerr` to apply everything in the auto-configured list

### arr-search (timer, no UI)

`arr-missing-search.timer` on andromon, nightly 04:00: searches a rotating
batch of monitored, missing Radarr movies whose `isAvailable` flag is true,
triggers `MissingEpisodeSearch` in Sonarr 30 minutes later, then processes a
rotating Whisparr batch another 30 minutes later. Filtering Radarr's backlog
before invoking `MoviesSearch` prevents the user-invoked search path from
bypassing the movie's configured minimum availability date.
Exists because RSS sync only grabs releases posted *after* the initial search
— without it, a request whose first search found nothing is never retried.
Whisparr is batched with a cursor in `/var/lib/arr-search/state.json` so the
job works through the backlog without spending the whole indexer quota in one
run. The default Whisparr batch is intentionally small (`10`) because each
scene can trigger native search plus supplemental code/title Prowlarr queries.

Whisparr also gets supplemental matching for releases its parser rejects. For
each selected missing scene, the helper queries the Prowlarr-backed indexers for
the scene code (for example `SIVR-427`) because Whisparr sometimes searches
studio/date terms instead of the code that indexers use in release titles.
Matching releases are added to SAB category `whisparr` with a normalized
code-style job name (`ABC-123` instead of `ABC.123`).

For non-code scenes, the helper falls back to title matching and queues SAB jobs
as `Studio YYYY-MM-DD Title`, which is the shape Whisparr can parse for StashDB
scene metadata. Completed helper grabs are remembered by GUID/SAB job ID, and
completed jobs get a bounded Whisparr `DownloadedMoviesScan` against the
completed SAB path. Once Whisparr reports a movie file, the helper archives the
corresponding SAB history item without deleting downloaded files. Failed or
missing history entries are pruned, while downloads that exhaust the bounded
scan attempts are archived in SAB and retained on disk for manual
import. This keeps Whisparr from reparsing stale completed jobs every minute.
Logs: `journalctl -u arr-missing-search`.

Operational lesson: if SAB has a raw dotted-code Whisparr job near the top of
the queue, first check whether Whisparr can parse that exact SAB name. Valid
NZBFinder releases like `SIVR.427...` can still be invisible to Whisparr's queue
tracking until requeued as `SIVR-427`. If a bad SAB job is deleted, stale
`arr-search` state for that GUID is pruned on the next helper run so it can
retry the same release with a canonical SAB `nzbname`.

### immich-monitor (timer, no UI)

`immich-textfile.timer` on andromon, every 10 min (role `monitoring/immich`,
tag `immich-monitor`): hits Immich's `/api/jobs`, writes `immich_queue_paused`
and `immich_queue_jobs{queue,state}` to the node_exporter textfile collector,
and **emails `alerts@batjaa.site` → me when `thumbnailGeneration` is left
paused** (debounced via `/var/lib/immich-monitor/alert-state.json`).

Exists because of a past failure: one corrupt JPEG segfaulted libvips inside
immich-server, BullMQ retried it nightly → crash-loop. The stopgap was pausing
the whole thumbnail queue from the UI, which is invisible to the Kuma HTTP
check (server stays "healthy") — so thumbnails silently stopped for every new
upload for weeks. This collector makes the paused state observable + alertable.
If it fires: look for a poison asset (probe missing-thumbnail originals through
sharp, one subprocess each; exit 139 = the culprit), delete it via
`DELETE /api/assets {force:true}`, then resume with
`PUT /api/jobs/thumbnailGeneration {command:'resume'}`. Logs:
`journalctl -u immich-textfile`.

### Plex ↔ *arr library updates

inotify does not propagate through the mergerfs union, so Plex can never
see new files on its own. Two config-managed mechanisms cover it:
- Radarr/Sonarr "Plex (Ansible)" connect notification → partial scan of
  the imported path within seconds (mapFrom/mapTo translate
  `/storage/Media/*` to Plex's `/movies` + `/tv` mounts)
- Plex hourly scheduled scan (`/:/prefs` set by the plex role) as backstop

---


## Suvd workspace: `https://suvd.batjaa.site` (public, form login)

Isolated Linux desktop (linuxserver Webtop + Chrome) on `wormmon` for
Suvd's resale listings (Vinted, eBay, and similar). It is not a Coolify
app. The role is `roles/containers/services/suvd-workspace`.

**Auth:** a form-login page at `https://suvd.batjaa.site/_suvd-auth/login`,
served by a localhost `suvd-auth` service on andromon. The browser
keeps a 30-day `Secure`/`HttpOnly` cookie after a successful sign-in.
Username and password are the existing
`suvd_workspace_swag_user` / `suvd_workspace_swag_password` values in
`host_vars/andromon/secret.yml` (and the 1Password login
`suvd.batjaa.site` in the Family vault). The bcrypt htpasswd file is
`/opt/docker/data/swag/nginx/.htpasswd_suvd`. Webtop's own HTTP basic
auth is disabled (no `PASSWORD` env, no browser popup). The published
Webtop port on wormmon is firewalled so only andromon (and wormmon
itself) can reach it. Never commit or paste credentials.

- The login form is rate-limited (`suvd_login` 8 r/m). The desktop
  session keeps a modest flood cap (`limit_req` 30 r/s, `limit_conn`
  32). Failed form logins return HTTP 401.
- Sharing links and passwordless sudo are disabled in the container.
- Google Chrome is launched through `/usr/local/bin/wrapped-google-chrome`
  (same pattern as linuxserver's `wrapped-chromium`) so the XFCE icon,
  menu, and `xdg-open` work inside the container. A desktop shortcut is
  installed at `~/Desktop`. `security_opt: seccomp=unconfined` is in the
  role for a later approved recreate; until then the wrapper adds
  `--no-sandbox --test-type`.

**Auto-configured:**

- Container on wormmon, bound to `192.168.50.40:3015` and limited to andromon, data in
  `/opt/docker/data/suvd-workspace`, Docker network `suvd-net`
  (`172.30.80.0/24`). No Docker socket, no other volumes.
- Isolation rules on wormmon (`suvd-workspace-egress.service`) allow DNS
  and the public internet, drop LAN / other Docker networks, and allow
  inbound Webtop access only from andromon (and wormmon itself).
- SWAG vhost on andromon, Cloudflare CNAME `suvd` → `ddns.batjaa.site`
  (`proxied: false`), Pi-hole split DNS to andromon.
- Nightly 03:30 rsync from wormmon to `/mnt/backup_pool/_suvd_workspace`
  on andromon, using a dedicated SSH key that can only run
  `rrsync -ro` on that volume.
- Homepage tile (andromon).

**Manual / optional:**

- Add an Uptime Kuma monitor at `https://status.batjaa.site` for
  `https://suvd.batjaa.site`. Treat HTTP 302 (redirect to the form
  login) as up when unauthenticated. Subscribe it to the Postmark notification.
- Suvd signs into Vinted and other sites inside the desktop herself.
  eBay listings should use the official Sell/Inventory API once keys
  exist; do not register those keys until she is ready. Browser logins
  live in the persisted Chrome profile and will be copied by the nightly
  backup, so keep the backup volume private.
- After adding the split DNS record, flush client DNS before testing.


**eBay API (not registered yet):** when you are ready, Suvd should use her
eBay seller account to get production keys. Do not reuse a personal
developer sandbox keyset for live listings.

1. Sign in at https://developer.ebay.com/ with the eBay account that will
   own the listings, or create a developer account attached to it.
2. Create an application and a **production** keyset (App ID, Cert ID,
   Dev ID, and client secret). Keep the sandbox keyset for tests only.
3. Request access to the Sell APIs, at least Inventory. Account and
   Fulfillment are usually needed later for policies, orders, and
   shipping.
4. Configure OAuth 2.0 (authorization code grant, not client
   credentials). The seller must approve scopes such as
   `https://api.ebay.com/oauth/api_scope/sell.inventory` and
   `https://api.ebay.com/oauth/api_scope/sell.inventory.readonly`.
5. Complete any eBay App Check / marketplace-account-deletion
   requirements if production access is held for review.
6. Store the production client id, client secret, and the user's refresh
   token in the Ansible vault. Do not put them in the Webtop profile
   or in git.

**Toggle:** `enable_suvd_workspace: true` in `host_vars/wormmon/vars.yml`.

## AI / agents

### Ollama — `https://ollama.batjaa.site`

**Where it runs:** `greymon` (Windows, not Ansible-managed)

**Manual requirements on greymon:**
- Start Ollama bound to the LAN, not only localhost.
- Ensure Windows Firewall allows `11434/tcp` from the local network.
- Pull at least one coding-oriented model before testing Open WebUI.

This repo assumes Ollama is reachable at `http://192.168.50.30:11434`.

### Open WebUI — `https://chat.batjaa.site`

**Where it runs:** `andromon`

**Auto-configured by Ansible:**
- Docker container on `127.0.0.1:3014`
- SWAG reverse proxy for `chat.batjaa.site`
- upstream Ollama URL set to `greymon`
- shared `agents-net` Docker network for tool servers

**Manual first-run:**
- Visit `https://chat.batjaa.site`
- Create the first account; it becomes admin
- Confirm the Ollama connection works
- Select a model and run a smoke test prompt

**Important behavior:**
- Tool registrations seeded by `TOOL_SERVER_CONNECTIONS` only reliably apply
  on first boot with a fresh Open WebUI data dir
- Later tool changes should be done via API/bootstrap automation or by
  recreating the Open WebUI data volume

### Tool agents

The long-term pattern here is:

- Open WebUI for chat and tool orchestration
- one small container per service-domain integration

Current scaffold:

- `movie-agent` on the `agents-net` Docker network

For the architecture and rollout strategy, see
[`docs/agents.md`](/Users/batjaa/git/home-server/docs/agents.md).

### Hermes — `https://agent.batjaa.site` (autonomous coding agent)

Different from the tool agents above: Hermes is asynchronous and autonomous —
you hand it work over Telegram (or via the vault), it grinds in the background and
opens PRs. Full architecture in
[`docs/hermes-agent.md`](/Users/batjaa/git/home-server/docs/hermes-agent.md).

- Image `nousresearch/hermes-agent:latest`, runs on `andromon`, state in
  `/opt/docker/data/hermes/` (backed up). Model backend = greymon Ollama.
- Dashboard on `agent.batjaa.site` (internal-only, HTTP basic auth).
- Opt-in: `enable_hermes: true` in `host_vars/andromon/vars.yml`.

Vault secrets in `host_vars/andromon/secret.yml`:

```yaml
hermes_github_token: "<fine-grained PAT, bot account, contents:write on feature branches + PR rw>"
hermes_telegram_bot_token: "<from @BotFather>"
hermes_dashboard_password: "<basic-auth pw>"
hermes_api_server_key: "<openssl rand -hex 32>"
```

Manual setup steps (UI/CLI-only, not yet automated):

- One-time interactive setup writes `~/.hermes/config.yaml`:
  `docker run -it --rm -v /opt/docker/data/hermes:/opt/data nousresearch/hermes-agent setup`
- GitHub: create the bot account + fine-grained token, enable branch protection on
  `main` of each target repo (require PR + CI + review).
- Telegram: create the bot via @BotFather; confirm the allowed-users schema.
- The host Docker socket is intentionally **not** mounted — see the security note
  in `docs/hermes-agent.md` before changing the sandbox execution model.

---

## Monitoring

### Uptime Kuma — `https://status.batjaa.site`

Runs on tentomon, with SWAG on andromon proxying to its LAN port 3001.
`uptime_kuma_image` pins the managed release to 2.5.4.

```bash
ansible-playbook main.yml -l tentomon --tags uptime-kuma
```

Before changing the image, the role pulls it and makes a verified archive of
all stopped application data, including SQLite journals, under
`/opt/docker/backups/uptime-kuma/`. The previous image reference is stored beside
each archive. Backups are outside the live data directory.

The v1-to-v2 history migration can take hours on the Pi. Leave it running:
Docker can report healthy and the UI can return HTTP 200 while migration is
still underway. The role waits for the normal UI, container health, and the
explicit database migration marker. A readiness timeout leaves the container
running for investigation.

The upstream v2.5.4 converter misinterprets stored UTC timestamps when run in a
non-UTC process timezone. The role detects the database state (including
restored data without a container), converts v1 history in UTC, and restores
the configured timezone only after completion. A rerun waits for an already
active migration; an interrupted, stopped migration requires restoring the
backup. Never manually start v2 against a v1 archive with a non-UTC `TZ`.

The verified statistics-repair workflow and its backups are recorded in
[the September 13 upgrade record](service-upgrades-2026-09-13.md). Recovery
helpers under this role's `files/` directory are offline tools, not routine
Ansible tasks. Live repair requires stopping Kuma from the final snapshot
through application of the statistics and restarting it to clear cached values.

Rollback requires stopping Kuma, preserving the migrated data separately,
restoring the complete pre-upgrade data archive, and recreating the previous
image. Never start v1 against the migrated v2 database. Monitor definitions,
notification configuration, and history live in the data directory and should
be checked after an upgrade.

### Prometheus — `127.0.0.1:9090` (andromon-internal only)

Scrapes:
- `localhost:9090` (self)
- `192.168.50.20:9100` (andromon node_exporter)
- `192.168.50.10:9100` (tentomon node_exporter)
- `cadvisor:8080` (container metrics)
- node_exporter textfile collector picks up `/var/lib/node_exporter/textfile_collector/storage.prom` (SMART, btrfs scrub, backup status)

Edit scrape jobs in `host_vars/andromon/vars.yml` →
`prometheus_scrape_jobs`.

### Grafana — `https://grafana.batjaa.site`

**Auth:**
- `grafana_admin_user` (e.g. `batjaa`)
- `grafana_admin_password`

**Auto-configured dashboards** (provisioned, read-only):
- Home (overview — set as default home page)
- Node Exporter Full
- Cadvisor exporter
- Storage Health

Adding new dashboards: drop a JSON file in
`roles/containers/monitoring/grafana/files/provisioning/dashboards/` and
re-run `--tags=grafana`.

---

## PiKVM — `kvm.<host>.home.local` (internal only, self-signed cert)

Out-of-band recovery for physical machines — useful when a host has no
network or won't boot. One PiKVM per managed box, named after its target:

| URL | IP | Attached to |
|---|---|---|
| `https://kvm.andromon.home.local` | `192.168.50.21` | `andromon` (media + *arr stack) |
| `https://kvm.greymon.home.local` | `192.168.50.31` | `greymon` (LLM/gaming PC) |
| `https://kvm.wormmon.home.local` | `192.168.50.41` | `wormmon` (planned web host) |

**Auth:** username/password set during PiKVM image flashing (separate
device, not Ansible-managed). Defaults to `admin/admin` if untouched.

**Cert:** the device serves its own self-signed cert; browser warns on
first visit. Accept and save the exception.

**Hardware setup:**
- HDMI from andromon → PiKVM HDMI in
- USB from PiKVM → andromon USB (acts as keyboard + storage emulation)
- Ethernet on the LAN

**Use cases:**
- BIOS / boot menu access from a browser
- Console attach if SSH is dead
- Emulate a USB drive to install OS without physical access
- Power button via the optional ATX board

The PiKVM stays on its own factory image — we don't manage it via Ansible.
Backups: any custom config you do via the web UI lives on the SD card and
is not backed up here.

## Manual config NOT in Ansible (recovery checklist)

If you're rebuilding and `_docker_data` is also gone, these are the
human-only steps you'll have to redo:

- [ ] Cloudflare API token (regenerate, paste into both vaults)
- [ ] Postmark Server API Token (regenerate, paste into andromon vault)
- [ ] Plex claim token (one-time, from plex.tv/claim)
- [ ] NZBGeek API key (from your NZBGeek account → API Key)
- [ ] Newshosting username + password
- [ ] OpenSubtitles.com signup + Bazarr provider config
- [ ] Plex friend invites (re-share library, re-invite emails)
- [ ] Jellyfin friend accounts (recreate on Dashboard → Users)
- [ ] ZenWifi router config:
  - DHCP reservations for tentomon (`.10`), andromon (`.20`),
    pikvm (`.21`)
  - DNS server → `192.168.50.10`
  - Port forward `:443/tcp` → `192.168.50.20`
- [ ] Tailscale split-DNS for `home.local` + `batjaa.site` →
  `192.168.50.10`
- [ ] Cloudflare apex `batjaa.site` A record + MX records (Hover) — these
  predate our `cloudflare_records:` and aren't tracked
- [ ] Suvd workspace form-login password if
  `host_vars/*/secret.yml` and the 1Password login item are also gone
