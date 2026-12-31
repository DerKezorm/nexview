# Changelog

Nexview counts in `MAJOR.MINOR.PATCH`:

- **PATCH** (0.2.**1**) – fixes only, nothing new.
- **MINOR** (0.**3**.0) – new features; everything that worked keeps working.
- **MAJOR** (**1**.0.0) – something behaves differently than before and needs a
  hand when you update.

The topmost number is the one being worked on. It is not released as long as no
tag exists for it.

---

## 1.12.2 – 31.12.2026

### Security

- **Web push could be pointed at the own network.** Any account could register a push
  address that leads to a service in the home network, have Nexview send it a request, and
  read the status off the test message. Contents could not be read. Now the address has to
  be `https` on the usual port, every address its name resolves to has to be public, and the
  connection goes to exactly the address that was checked. Web push no longer goes through a
  proxy set in the environment.

## 1.12.1 – 28.12.2026

### Security

- **Files outside the web interface could be read without signing in.** The route that
  serves the interface did not check that a requested path stayed inside its folder. Anyone
  who could reach Nexview could read every file the Nexview process can read, including the
  database and `secret.key`. This affects every version up to 1.12.0. The path is now
  resolved first and has to lie inside the folder of the interface. Please update. If your
  Nexview can be reached from the internet, also renew what may have been read; the release
  notes say how. Reported by @Srivibhu. (#20)

## 1.12.0 – 27.12.2026

### Added

- **Notifications on the iPhone and iPad app.** The app can sign a device on, and each
  device chooses for itself what it gets: a finished title, a decision on a request, a
  reply to a ticket and so on, and for approvers and administrators what waits for them.
  Tapping one opens the title, the ticket or the list it is about. The first time, the
  choice follows the web push switches in the profile; after that the two are separate.
  Apple only takes such notifications from the maker of the app, so they pass through a
  relay (`https://push.nexapps.dev`). They are sealed for the device before they leave
  Nexview, and neither the relay nor Apple can read them. Nothing contacts the relay until
  a device has turned notifications on. `NEXVIEW_PUSH_RELAY=` (empty) switches them off. Needs
  a version of the app that knows them. For app developers: `docs/app-notifications.md`.

### Fixed

- **Revoking an API key also stops its callback on older installations.** Databases set up
  before 0.30 kept a Home Assistant callback after its key was revoked, or its account
  deleted, and Nexview went on calling it.

## 1.11.5 – 25.12.2026

### Fixed

- **A slow disk no longer locks everyone out.** Every save waited for the disk
  while it held the write lock of the database. On a NAS whose disks sleep or
  are busy that took seconds, and after five of them the next one to save got
  "database is locked", shown as "The server ran into an error". The database
  now runs with `synchronous=NORMAL`: Nexview waits for the disk only when the
  write-ahead log goes back into the database. After a power cut the last
  changes before it can be missing; the database stays intact. A crash or
  restart of Nexview alone loses nothing.
- **Reading with an API key no longer waits for someone who is saving.** "Last
  used" is only a note now: if the database is busy, the next request writes
  it.

## 1.11.4 – 22.12.2026

### Fixed

- **Person pages load again.** With a second version set up, such as 4K, the
  page of an actor or director could end in "The server ran into an error".
  With nexcrate this hit administrators, with Radarr and Sonarr everyone who
  may request the second version. (#19)
- **Person pages show what you already have.** Titles in the library could
  stand there as not requested: with Radarr and Sonarr for everyone, with
  nexcrate for administrators from the second title on.
- **Old icons in the browser cache are passed by.** The icon addresses carry a
  version now, so a browser that still holds the icons from before 1.11.3
  loads the new ones.

## 1.11.3 – 21.11.2026

### Fixed

- **A web app installed after an update shows the new icon.** Icons and the
  favicon came without a cache header, so the browser kept them as long as it
  guessed. After the new icon in 1.11.2, Chrome installed the web app with the
  old icon from its cache, even after uninstalling it. The browser now asks
  before it uses them, like it does for the manifest.

## 1.11.2 – 21.11.2026

### Changed

- **New icon: a popcorn bucket.** Logo, browser tab and the icons for the
  home screen are new. The logo follows light and dark mode; the browser tab
  follows your system.

### Fixed

- **Log lines from the iPhone and TV apps show up again.** A request made with
  an API key or a paired device names the key next to the user, in brackets
  (`alex [Apple TV · Living room]`). The log view took such lines for the
  continuation of a stack trace and left them out, so they were missing from
  the log page, the error count and the search.

## 1.11.1 – 17.11.2026

### Fixed

- **Many requests at once no longer freeze Nexview.** A TV client such as
  Litefin sends dozens of requests at the same time while you browse. Each of
  them held one of fifteen database connections while waiting for TMDB, and
  the sixteenth waited for a free one without letting the others finish. Web
  interface, Seerr-compatible API and background jobs then stood still in
  steps of 30 seconds and logged "QueuePool limit of size 5 overflow 10
  reached". The number of connections is no longer capped; five are still
  kept for reuse. Reported in #17.

## 1.11.0 – 16.11.2026

### Added

- **`NEXVIEW_SEERR_PORT` sets the port of the Seerr-compatible API.** App
  catalogs such as TrueNAS can only publish a port they can also set, and they
  set it through the environment. When the variable is set, Nexview listens on
  that port, the settings page shows it locked, and the API is on by default.
  Switching it off in the app still wins. Without the variable nothing changes.

## 1.10.2 – 16.11.2026

### Fixed

- **Title pages open faster.** A title page asked nexcrate about the same
  titles twice and one question after the other: up to twenty for a series.
  It now asks each title once and the independent questions at the same time.
  Measured on a test setup with nexcrate's usual delays: a film's page in
  under 1.5 s instead of about 4 s, a series' in about 2 s instead of 7 s. The
  answers are the same as before.
- **Counting errors in the log is quicker.** The dashboard tile and the analysis
  count the errors in the log on every call; lines without that level are now
  skipped before the pattern runs.

## 1.10.1 – 16.11.2026

### Fixed

- **Discover lists no longer hold up everything else.** Opening the discover
  lists read each title's stored TMDB data on the server's main loop, so every
  other request waited until the lists were done: a TV app's quota and own
  requests came back after seven seconds instead of at once. These reads now
  run beside the loop, and other requests answer while the lists load.

## 1.10.0 – 16.11.2026

### Added

- **Whole title page for TV apps.** A TV app can now get the full title page of
  the web interface, cast and trailer included, so it can show them for titles
  that are not in the library yet. The account's age limit applies as in the
  browser. For app developers: `/api/app/1/detail/{type}/{id}`, described in
  `docs/app-discover.md`.

## 1.9.0 – 15.11.2026

### Added

- **People for TV apps.** A TV app can show an actor's films and series with what
  nexview knows about each one (in the library, requested, missing), so it can offer
  the missing ones for a request right on the actor's page. The biography comes in the
  app's language, in English where TMDB has none in that language. Titles above an
  account's age limit never appear. For app developers: `/api/app/1/person/{id}` and
  `/api/app/1/people`, described in `docs/app-person.md`.

## 1.8.0 – 15.11.2026

### Added

- **Discover for TV apps.** Three lists of what is not in the library yet, for a TV
  app's Discover screen: new on streaming services in your region, recently out
  (cinema and home release), and popular of all time, each for films or series and
  by genre. Series with missing seasons stay in, titles above an account's age limit
  never appear. For app developers: `list` on `/api/app/1/discover/{type}` and
  `/api/app/1/discover/genres/{type}`, described in `docs/app-discover.md`. Without
  `list` the call answers as before.

## 1.7.0 – 14.11.2026

### Added

- **Connect a TV with a code.** A TV app shows a short code and a QR code; you confirm it
  on your phone or computer under `/link`, and the TV gets a key of its own with your
  permissions, or, as a parent, with your child's. The key appears under API tokens (or
  the child's devices) and can be revoked there. For app developers: two new calls under
  `/api/app/1/device/`, described in `docs/app-device-pairing.md`.

## 1.6.0 – 14.11.2026

### Added

- **Seerr-compatible API.** Apps that send requests to Seerr can send them to Nexview
  instead: switched on under Settings → System → Seerr API, Nexview answers like Seerr on a
  port of its own (5055 by default). The Seerr API key is a Nexview API token, and requests
  follow the rules of the account it belongs to. Supported and tested for Silo's Seerr
  plugin and the Litefin plugin for Jellyfin
  ([#17](https://github.com/DerKezorm/nexview/issues/17)).

## 1.5.1 – 11.11.2026

### Fixed

- **Downloads page with nexcrate.** A download at a fractional percentage (qBittorrent
  reports 84.5) made the whole admin Downloads page fail with an error. Progress is now
  shown in whole percent ([#16](https://github.com/DerKezorm/nexview/issues/16)).

## 1.5.0 – 02.11.2026

### Added

- **Titles in any language.** The default language now offers more than twenty TMDB
  languages, such as French, Spanish, Dutch or Portuguese (Brazil), instead of German and
  English only. Lists, search and title pages show titles and texts in that language
  ([#15](https://github.com/DerKezorm/nexview/issues/15)).

### Changed

- The interface and mail stay German or English: with another default language, new
  accounts and invitations start in English.
- The default language now reaches signed-in accounts: an account whose interface matches
  the house language gets the full default language (`fr`, `de-AT`); one that switches to
  the other interface language gets that one. Before, the interface language always won,
  so the default had no effect on them.
- A default language that is not a TMDB code (`fr`, `pt-BR`) is refused with
  `tmdb_language_invalid`.

## 1.4.1 – 31.10.2026

### Added

- **What's new tells you about the iPhone app.** nexview is on the
  [App Store](https://apps.apple.com/app/nexview-app/id6823895623), and the
  [Android test](https://github.com/DerKezorm/nexview/discussions/14) needs 20 testers. A
  section of What's new can now carry a link.

### Fixed

- A page the browser translated no longer goes blank when something on it changes.
- The notice for 1.4.0 never appeared, because its text sat in the wrong place. It is now
  in the What's new window.
- The Discord avatar comes from the repository, not from the project site.

### Changed

- Sign-in module 1.0.14.

## 1.4.0 – 17.10.2026

### Added

- **The daily work in the iPhone app.** `/api/app/1` now also carries what an administrator
  does every day: the dashboard (counters, findings, disk), stuck downloads with their
  actions (choose a file, retry, remove and search again, remove), users (role, quotas,
  active, resetting quota and storage), invitations, feedback and replies, the blocklist,
  the recycle bin, and the decision on given-up titles (to the house, delete, stop
  following). Setting things up stays in the browser.
- **The everyday parts for everyone.** The bell, the calendar, hearts, the Plex watchlist,
  tickets with replies, ratings, giving up storage and taking it back, and the shelves of
  Browse, all under `/api/app/1`.

## 1.3.0 – 16.10.2026

### Added

- **Connect the nexview iPhone app with a QR code.** Under Profile, Account, Security,
  "Connect the iPhone app" shows a code the app scans. The app fetches its own key once, with
  exactly the rights of your account; it then stands under API tokens like any other
  and can be revoked there. A code lives ten minutes, works for one device, and leaves
  nothing behind if nobody scans it. The address in the code is the public address
  from Settings, or the one your browser uses.
- **Parents connect their child's device.** Under Profile, Children, each child account
  has "Connect a device" and a list of its devices. The device signs in as the child
  and sees exactly what the child sees in the browser: categories, search, wishes.
  Child accounts still cannot create keys themselves.
- **`/api/app/1`, the surface of the iPhone app.** The same handlers as the web
  interface under a second address, held by its own promise test, so an app already
  on a phone keeps working when the server updates. It is meant for the app; for your
  own integrations `/api/v1` stays the documented interface.

## 1.2.1 – 16.10.2026

### Fixed

- **A movie or series that left nexcrate and came back stays in the library.** Removed
  and added again between two looks, or restored from nexcrate's recycle bin, the
  title arrived in nexcrate's change list twice: once as removed, once as present.
  Nexview applied the removal last and lost the title until the next full read. Each
  entry now counts by its change number, so the older removal no longer wins.

## 1.2.0 – 15.10.2026

### Added

- **Each account chooses which versions its cards show** (#13). A card in Discover,
  Search and lists carried a badge for every other version it could be requested in,
  "not requested yet" included: with HD, 4K, Cartoon and Kids that was three badges on
  every poster. Out of the box a card now shows the main version only. Under Profile,
  Versions on cards, every account ticks the versions it wants to see, and chooses
  whether they show only when requested or available (the default) or always. The
  title page still lists every version with its status.

### Fixed

- **Signing in right after signing out keeps the new session.** Whoever signed out and
  at once signed in again, through a provider button or with a password, could land
  back on the sign-in page although the sign-in had worked: the answer to the sign-out
  arrived late and took the new session's cookie with it. A new sign-in now waits until
  the sign-out is through, five seconds at most.
- **Reloading right after signing out stays signed out.** The sign-in page appeared
  before the server had confirmed the sign-out. Whoever reloaded or closed the tab in that
  moment cut the sign-out short, the session cookie stayed, and the reload was signed in
  again. The sign-in page now waits for the server's answer, five seconds at most.

## 1.1.2 – 12.10.2026

### Fixed

- **A Jellyfin that is still starting is recognised as Jellyfin.** Jellyfin 12 answers
  for a few seconds after a start or an update before it is ready: first a startup
  service that writes its server info in a different spelling, then "loading" pages.
  Connecting in that window said there was no Jellyfin server at the address, or only
  "HTTP 503". Nexview now recognises the server and says it is probably still starting.
  Checked against Jellyfin 12.2.0, fresh and as an update from 10.11.11; the stored
  access survives the update.
- **Migrating from Seerr no longer stops at a newer Seerr version** (#12). The
  migration refused every Seerr version newer than the last one it had been tested
  against, so Seerr 3.5.0 could not be migrated at all, and "Read it" only showed the
  same screen again. A newer version now runs with a notice that names the last tested
  version and asks for an issue if something looks wrong; nothing is written before
  you have seen the preview. Only versions older than 3.0 are still refused. Tested
  up to Seerr 3.5.0.
- **Migrating from Seerr no longer takes a user name for an email address.** Seerr
  fills the email field of Jellyfin accounts without an address with the user name.
  Nexview used to create those accounts with addresses like `alex`; they now come
  without an address, like any Jellyfin account.

### Changed

- The startup log line about the media server says `configured=` instead of
  `connected=`. It reports the stored settings and never asked the server; the live
  check is on the media server settings page.

## 1.1.1 – 11.10.2026

### Fixed

- **Signing in through Plex only uses an address Plex has confirmed.** At the first
  sign-in with Plex, an address that plex.tv had not confirmed could still find an
  existing account, or redeem an invitation sent to that address. Nexview now takes the
  address only when plex.tv reports it as `confirmed`; otherwise the sign-in goes on as
  without an address (sign in to the account and link Plex in the profile). Jellyfin and
  Emby send no address and are not affected.

### Changed

- The README now says when `NEXVIEW_COOKIE_SECURE=on` is still needed behind a TLS proxy.

## 1.1.0 – 11.10.2026

⚠️ **Make a backup before updating.** The update rebuilds the sign-in provider tables
and moves the links of each person to the new ones. Nexview writes a backup to
`sicherungen/` in the data directory first (*Before update to 1.1.0* in its name) and
names the file in the start log. **Going back to 1.0.1 works only with that backup**,
as described in the README under *Going back to an older version*.

### Added

- **Sign-in follows the shared blueprint of the nex apps** ("Anmeldung mit OIDC und
  authentik"), through the shared module `nexoidc` 1.0.12: several providers at once
  with one button each, **authentik in one step** with a blueprint to download,
  **Microsoft Entra ID** with `common` and `organizations`, invitations accepted through
  the provider (`/api/oidc/<slug>/start?invite=`), password sign-in that can be switched
  off once a provider is on (never for the operator), provider marks and unlinking in
  the users list.
- `NEXVIEW_CLIENT_IP=proxy` now also takes the scheme from `X-Forwarded-Proto` (the
  rightmost value), so the redirect address behind a TLS proxy is `https`.

### Changed

- **No more linking through a confirmed e-mail address.** A person is recognised only by
  the identity at the provider. Links made that way before are already stored and keep
  working; new people link in the profile (with their password) or come with an
  invitation.
- The routes moved to `/api/oidc/...`. The redirect address of providers set up with 1.0.1
  (`/api/auth/oidc/<slug>/callback`) stays valid for those entries.
- Changing a provider's issuer drops its links; removing a provider removes its links.
- Saving the public address asks first when a provider knows the old redirect address
  (`409 public_url_change`).
- **A media-server sign-in no longer finds an account through an unconfirmed address.**
  An address taken over from a sign-in provider, or typed into the profile and not yet
  confirmed through the link in the mail, no longer links a Plex, Jellyfin or Emby sign-in
  to that account (`409 mediaserver_link_in_profile`); sign in to the account and link the
  media server in the profile instead. Accounts linked to a provider in 1.0.1 count as
  having their address from the provider until it is confirmed.
- Invitation keys in the address (`?invite=`) are masked in the log.
- **Plex, Jellyfin and Emby only match addresses Nexview has confirmed.** If you run a
  media-server sign-in, check that your people have confirmed their address in the
  profile, or set it yourself as operator; nobody else is matched through it any more.

### Fixed

- **Mails carry a `Date` header.** Some providers dropped mails without one silently.

---

## 1.0.1 – 07.10.2026

### Fixed

- **Two more refusals carry a code.** Approving while Radarr or Sonarr does not
  answer the question for folders and profiles now answers with the code of that
  failure (`arr_unreachable`, `arr_timeout`, ...) and the service, as handing the
  request over already did, instead of a bare German sentence. Cancelling a
  request that is neither running nor failed answers `409`
  `request_not_cancellable`, through `/api/v1` too.
- **A successful webhook test clears the warning it disproves.** After setting
  the address and testing the callback, the settings page showed "There is no
  address Radarr/Sonarr could reach Nexview at" right above "The call arrived"
  until the next upkeep round. The test now
  takes back a stale missing address, unreachable instance or failed proof.
- **A large Radarr or Sonarr library gets time to answer.** Fetching the whole
  movie or series list now waits up to 90 seconds instead of 15, and a storage
  measurement that missed an instance is tried again after five minutes instead
  of an hour.
- **A movie removed in nexcrate no longer shows "In library" for up to an
  hour.** When nexcrate reports that files went into its recycle bin or a title
  was removed, Nexview now reads the media server library (Plex, Jellyfin or
  Emby) again two minutes later, once for all reports in that time, instead of
  waiting for the hourly sync. nexcrate tells the media server itself; the two
  minutes give it time to rescan.
- **PyJWT updated to 2.15.1.** The library behind sign-in tokens had 14
  published security advisories for the pinned 2.13.0, one rated critical;
  2.15.1 has none.

## 1.0.0 – 27.09.2026

Nexview can now procure through **nexcrate** instead of Radarr and Sonarr. If
you stay with Radarr and Sonarr, little changes for you; what does is marked
"in Radarr mode too" below.

⚠️ **Make a backup before updating.** This update rewrites the database: the
quality tier ("standard", "4K") becomes a **version** with an id of its own,
and everything that used to name a tier, requests, storage entries, rights,
invitations, rules, points at it afterwards. The tier columns are dropped in
the process. The backup is the way back.

**Going back** means restoring that backup, not starting the old image on the
updated data: 0.35.2 would cancel open requests and drop 4K rights without a
word. Nexview writes the backup to `sicherungen/` in the data directory before
the update, with *Before update to 1.0.0* in its name, and says the file name in
the start log. Going back is a file swap while the container is stopped: copy
that backup over `nexview.db`, delete `nexview.db-wal` and `nexview.db-shm`,
then start the old version. Do not take the backup an older version writes when
it is started on the updated database (`nexview-automatisch-0.35.2-…` without
that comment): it already holds the new data. The README has the steps under
*Going back to an older version*.
A version older than 1.0.0 that is started anyway can no longer write to
accounts, rights, requests or storage entries; other data, such as favourites,
settings or tickets, can still change, so after such a start always go back
with that backup. From now on an older 1.x refuses to start on a newer
database.

### New

- **nexcrate as a way to procure.** One connection instead of up to four, and
  quality profiles, naming, folders and the recycle bin live over there. Setup
  asks on the first start which way procures.
- **A migration assistant** for installations already running on Radarr and
  Sonarr. Seven steps: the numbers up front, connecting plus a vetting check,
  mapping each current version onto a new one, checking whether nexcrate knows
  the titles something hangs on, the backup, the switch, and handing over the
  approved requests. ⚠️ **There is no way back except the backup**: Nexview
  refuses to switch until the file is really written.

  Mapping is one to one: two of your current versions cannot point at the same
  version in nexcrate, and the assistant says so while you are setting it up.
  Otherwise two versions would collapse into one, and a title held in both,
  the same film in 1080p and in 4K, would lose one of them. Where nexcrate has
  no counterpart, pick "None" and everything in that version is left untouched.

  Before the switch it lists every title that needs a decision, with the
  reason: nexcrate does not have it, it has it but without the TMDB id the
  storage key is built from, or two of your entries would end up in the same
  place anyway. Only a collision and a title with no TMDB id anywhere are left
  exactly as they are; a title nexcrate knows but that has no TMDB id of its
  own is rewritten under the TMDB id the entry already carries, and an open
  request behind an entry that is left untouched stays with it.

  The migration itself runs in one transaction and only then are Radarr and
  Sonarr left behind. If anything goes wrong, nothing has changed. Once
  switched, the admin dashboard carries a finding for requests left behind on
  a version the new way does not know (filter "Not handed over"), the report
  names how many rights lapse, and "open to everyone" travels with each
  version.
- **Whether you can request does not depend on Radarr.** The interface asks
  whether any version has something behind it, so the request button works in
  either mode, and only for versions the account is actually allowed to use.
  It used to ask `radarr_configured` in thirteen places, which is false once
  you procure through nexcrate.
- **Restoring a backup stops before it touches anything** when the database is
  still busy - usually a sync. It used to replace the file first and fail
  afterwards, leaving the installation with a new database and a process that
  remembered the old one.
- **What a title is waiting for is written on it.** One line per version:
  downloading, nothing found that fits the profile, not released yet, sitting
  out a delay. Radarr and Sonarr cannot say this; there the section is absent
  rather than claiming that nothing is wrong.
- **Deleted files come back.** Where procurement keeps a list instead of a
  folder, one click restores a file. If the title has left the library since,
  nexcrate adds it again and the file comes back unmonitored, which the row
  then says. Where it cannot, because the file is gone or the title cannot be
  added again, the row says so and the button stays closed.
- **The cleanup suggestion knows a file's age in nexcrate mode too.** nexcrate
  says since when each film and season takes space, and Nexview dates its
  storage entries from that, so titles nobody has watched for a long time show
  up there as they do with Radarr and Sonarr. Where nexcrate does not know the
  age, it stays unknown; Nexview never guesses one.
- **Rights hang on the version**, not on "4K or not": two switches per
  version, in Radarr mode too, and the check now also covers the main version
  (`fassung_not_allowed`). Until this was fixed, an account could still
  request a main version the operator had closed. In nexcrate mode the
  services page lists every version with its "open to everyone" switch, not
  only setup, and it stays there while nexcrate cannot be reached.

### Changed

- The tier is no longer a column. Outwards (`/api/v1`) `tier` stays and is
  derived from the version; `fassung`, `fassungen[]` and `beschaffung` are new
  and additive.
- In nexcrate mode the tools for Radarr and Sonarr are gone entirely: quality
  profiles, TRaSH, naming, path mapping, the webhook address, download
  collisions, the per-account profile blocklists, and picking folder and
  profile at approval. Their addresses answer `409 not_in_this_mode` instead of
  returning an empty list.
- `/api/settings/instanzen/gesundheit` and `.../verbindung` answer in both
  modes now; in nexcrate mode they list one instance.
- **The media server no longer creates storage entries**, in Radarr mode too.
  It keeps measuring an entry that Radarr, Sonarr or nexcrate reported once, so
  removing a title there still does not remove it from anyone's quota. But a
  film only the media server knows is now logged instead of counted. Jellyfin
  matches films by title and gets some wrong; on a real installation that
  produced 66 entries for files Radarr already counted, the same file twice.
  On the first start the entries the media server created are removed once.
  Films that really sit on disk without being in Radarr or nexcrate no longer
  count either: a title has to be in the acquisition service to count.
- **In nexcrate mode a new storage entry carries its own version.** It used to
  carry the Radarr version whatever the key said, and the media server looked
  for entries under a Radarr version that does not exist in this mode, so it
  never measured one of nexcrate's.
- **Texts name the way you procure through.** About forty places said Radarr
  and Sonarr in either mode: cancelling a request "removes it from Radarr or
  Sonarr", the analysis "has no Radarr or Sonarr instance yet", a health
  problem arrived as "Radarr/Sonarr reports a problem". In nexcrate mode they
  now say nexcrate, and where nexcrate differs they say what it does: it keeps
  a recycle bin Nexview can restore from.
- **Refusals carry a code, in both modes.** A second request for the same
  title or season answers `409` with an object (`request_already_exists`,
  `request_already_exists_season`, with the title), the same shape as
  `already_in_library`, instead of a bare sentence. Deferring a request whose
  account is within its limits answers `409 defer_nothing_to_wait_for`, since
  it would come straight back. Requesting and cancelling that fail at Radarr or
  Sonarr answer with an object naming the code (`arr_timeout`,
  `arr_unreachable`, ...) and the service, instead of a sentence in German.
  This applies to `/api/v1` too.
- **The title and season details say how sure they are.** `status_unconfirmed`
  is set when Radarr, Sonarr or nexcrate did not answer and the state shown is
  the last one known; `status_refused` when the service answered with a
  refusal. `/api/config` names `auto_freigabe` for each version.
- **Requests made in nexcrate mode record `nex` as their origin**, not `arr`.
- **Restoring a title nexcrate has removed needs nexcrate 0.3.0**, which adds
  the title again. An older nexcrate refuses it, and Nexview says why.

### Fixed

- **Requesting and approving did not work at all in nexcrate mode.** Creating
  a request still asked whether Radarr was configured, approving still asked
  for a target folder and quality profile that do not exist over there, and
  the library check compared against the main version regardless of which one
  was requested. All three now follow the requested version, and approving no
  longer needs a folder or profile in this mode.
- **Seasons and episode packages were measured wrong.** nexcrate's title list
  did not name seasons, so a switched installation lost every season entry on
  its first storage sync, and the status check reported finished seasons and
  packages as deleted the moment nexcrate briefly did not confirm them. Season
  and package state now comes from the title list itself, with an older
  nexcrate from each series' own page, and is left as it is when nexcrate
  does not answer, instead of being marked deleted.
- **Episode packages count their own files in nexcrate mode.** A package
  ("season 2, episodes 3 to 5") charged its requester nothing of its own while
  its season counted whole, and a finished package without a TVDB number was
  charged the entire season. Its size now comes from the files nexcrate names
  for each episode, so a file shared by two episodes and both halves of a
  double episode count exactly once, and the rest of the season is counted
  separately. An older nexcrate without these file names falls back to the
  episode sizes, capped at the season.
- **An episode package stopped counting when Sonarr failed to answer.** If the
  hourly count could not read Sonarr's episode files, the package's own
  storage entry was dropped and counted against nobody until the next good
  run. It now stays as it was.
- **Every nexcrate version counted as standard.** HD and 4K were not told
  apart, so a film held in both versions went to the first requester twice in
  storage, `/api/v1` reported `tier` "standard" for a 4K version, and the 4K
  badge and the 4K request block each followed their own rule and could
  disagree. Version class now comes from nexcrate itself, and one rule decides
  both badge and block.
- **The switch to nexcrate silently dropped things it should have kept.**
  "Open to everyone" and invitation rights never migrated at all; the backup
  check only looked at the file's name, not whether it actually opens as a
  database; and a series request could end up split from the entry it
  belonged to. All three are fixed.
- **Requests left behind after the switch went unnoticed.** An approved
  request whose version had been mapped to "None" stayed approved forever with
  only a log line; a request that kept failing to reach nexcrate was retried
  every two minutes, blocking younger requests behind it; and a temporary
  outage reaching nexcrate, or a request nexcrate simply had not answered yet,
  was wrongly cancelled or counted as failed. The hand-over now gives up after
  24 hours, only requests that truly got no answer count as failed, and the
  home page keeps a title's entry during an outage instead of showing nothing.
- **Ratings and a handful of smaller gaps in nexcrate mode.** Rotten Tomatoes
  and Metacritic now show on the title page with the credit OMDb requires,
  also for a film nexcrate does not hold, as long as nexcrate has a TMDB key;
  IMDb's own value had not been read at all, and a failing ratings batch no
  longer turns into a server error. The credit IMDb requires for its ratings,
  which cards and list rows have no room for, now stands once in the page
  footer. The calendar's "Mine", children's wishes,
  the watchlist and ratings now count every version a title is held in, not
  only the main one. Deleting the stored nexcrate key now works, the recycle
  bin no longer claims to be available without the right to use it, its
  address answers correctly in Radarr mode, a request with no version recorded
  no longer breaks the admin request list, and `/api/v1`'s guarantees are now
  checked in nexcrate mode too, not only with Radarr.
- **Switching to nexcrate on the settings page stranded everything.** The
  mode buttons switched without the assistant, and requests, storage entries
  and rights kept pointing at Radarr versions that no longer existed, with no
  way to repair it afterwards. Once there is anything to carry over, only the
  assistant switches now. A fresh installation still picks freely, and
  switching back to Radarr and Sonarr stays open.
- **The migration assistant lost its place.** A reload or a look at another
  tab threw it back to step one and forgot the mapping and the backup it had
  just written. It now keeps both for the browser session, drops only the
  lines that no longer fit, and asks before you leave the page during the
  backup and the switch.
- **Nobody could request anything in nexcrate mode.** The request form, the
  approval page and the approval of a child's wish still fetched Radarr's
  folders and profiles, which nexcrate mode refuses, and showed only that
  refusal. They now ask whether there is a target to pick at all.
- **Failed nexcrate downloads showed as running.** nexcrate's queue also lists
  failed downloads that were not cleared away. They stood under "Running" with
  a progress bar, and a request for the same title showed 100 percent. They
  are left out now, and the page says how many there are; a failed download
  that waits for you stays under "Needs you".
- **The calendar showed no posters in nexcrate mode.** nexcrate's calendar
  carries no images. Entries now take the poster from a stored request or
  from TMDB.
- **nexcrate's health findings came in English, and music counted.** The
  dashboard, the services page, the analysis and the notification quoted
  nexcrate's English sentence. They now translate the finding by its code and
  name the media type. A finding about music, which Nexview does not carry, no
  longer shows up as "the automatic is off".
- **Smaller things around the switch.** The switch step pointed to a mapping
  "above" that it does not show; the hand-over said "0 requests handed over"
  before it had run; approved requests had no filter of their own; the
  downloads page named Radarr and Sonarr; the download history showed raw ids
  like `radarr-standard` for entries from before the switch; and the backup
  made before switching was named "...-to-n.db".
- **The log finding counted 26 hours in summer time.** "Error lines in the last
  24 hours" drew its line in UTC while the log is written in local time.
- **A few episodes loaded the whole series in nexcrate mode.** nexcrate reads
  a request that names no seasons as every season, even when it names
  episodes, and treats missing word on future seasons as yes: five episodes of
  season 1 turned into eight seasons. Episode requests now name no whole
  season, season requests say whether future seasons are wanted, and a season
  with future seasons ticked brings that season and later ones, nothing more.
- **Findings from the second run in nexcrate mode.** The nexcrate settings
  page still showed "the automatic is off" for music; a film with its digital
  and physical release on the same day stood twice in the calendar; "why it is
  not there yet" appeared on a title page only after a reload once you had
  requested it; and the German interface called a program version "Fassung",
  Nexview's word for a version of a title. All four are fixed. Requests taking
  three seconds or more are now logged as a warning, so a slow page can be
  traced afterwards.
- **Every episode showed as missing on a title page in nexcrate mode.** The
  page asked nexcrate by the TVDB number, which nexcrate does not go by, and
  got no answer. It now asks by the TMDB number and for the version shown, so
  episodes that are there are marked as available again.
- **More small things in nexcrate mode.** A download whose video is cut off
  (`file_truncated`) had no text, and an unknown reason in the download history
  now shows its code instead of a raw text key; the prompts and messages behind
  the buttons on the downloads page still named Radarr and Sonarr; the log line
  for a handed-over request named Radarr or Sonarr instead of nexcrate; and
  retiring or deleting the files of single episodes now names no whole season,
  as a request does.
- **A second version of the same class showed what the media server had.**
  With a 3D version next to Full-HD, 3D showed "in library" on every film
  the media server had in HD, and a 3D request would have been refused. The
  media server knows resolutions, not versions: a copy now counts for the
  first version of its class only, and the same goes for a second 4K version.
- **A season with a few requested episodes counted as complete.** The count a
  season was measured against held only the episodes being watched for, so two
  requested episodes of 22 read "complete". It now counts every episode that
  has aired, in both modes, and the season shows "2 of 22".
- **The automation box offered nothing in nexcrate mode.** It showed a switch
  and a text about rules, but no rule could be set, because the list came from
  Nexview's table for Radarr and Sonarr. nexcrate decides itself what happens
  with stuck downloads; the box now says so and links there, and Nexview no
  longer acts on its own in that mode. It still tells you when the same
  download gets stuck again and again.
- **The approval switch named no version.** "Approve movies automatically"
  stood next to "4K · Movies without approval" as if it applied to every
  version; it applies to the main one. With nexcrate's named versions it now
  reads "Full-HD · Movies without approval", in the account dialog and in the
  invitation wizard; with Radarr and Sonarr it stays as it was.
- **Storage could land with the wrong person.** A new storage entry went to
  whoever had requested the title in the same tier, so with 3D next to Full-HD
  a 3D request carried the Full-HD file. It now goes by version; requests from
  before the switch to nexcrate, which keep their old version, still count by
  tier. A series without a TVDB number is now found by its TMDB number, where
  its entry used to fall to the house.
- **Signing out did not end the session on the server**, in Radarr mode too.
  It only removed the cookie from the browser; a copy of that cookie taken
  earlier kept fetching fresh access for up to 30 days. Signing out now ends
  the session itself: every copy of its cookie and the access token still in
  use stop working at once, while your other devices stay signed in.
  ⚠️ **Everyone signs in once after this update**, because sessions from
  before it carry nothing that signing out could end.
- **The first administrator was locked out without a mail server.** Setup
  said the address "counts as confirmed right away", but the account was
  created unconfirmed, so after the first session ended, signing in was
  refused and the confirmation mail could not be sent. The address now is
  confirmed right away, and the owner signs in even with an unconfirmed
  address, for instance after changing it without a mail server. Every other
  account, further administrators included, still needs a confirmed address to
  sign in with a password, and the confirmation mail now says so instead of
  claiming only that requests are blocked.
- **An empty request created an account deletion ticket.** A bare POST to
  `/api/tickets/kontoaufloesung` filed a real request with the administrators.
  It now has to carry `{"bestaetigt": true}`, which the confirmation dialog
  sends.
- **Cancelling a request left its download running**, in Radarr mode. The
  title left Radarr or Sonarr, but the download went on in the download client
  and put its files on disk, although the dialog promised they would go.
  Cancelling and withdrawing now remove the entry from Radarr's or Sonarr's
  queue as well, and the download client drops it.
- **A title the library knew without a file could not be requested.** Every
  title Radarr or nexcrate listed was refused as "already in your library",
  file or not; after a switch to nexcrate that was every title still missing
  from the old library. Only a downloaded title counts as there now. Catalog,
  search, calendar, recommendations and a child's wish list offer the request
  button again, a parent approving such a wish gets a request instead of
  "already there", and in Radarr mode a request for such a movie switches its
  monitoring on and starts a search.
- **Titles Radarr or Sonarr already held showed as requested.** The calendar
  and the title pages said "already requested, on your list" for titles the
  account had never asked for. Only an active request counts as requested now.
- **The calendar dropped episodes on the last day of its window**, and with
  them the next episode of a running series. Radarr and Sonarr read a bare end
  date as midnight; the window now reaches to the end of its last day.
- **A 4K request could slip past the 4K right**, in Radarr mode. A quality
  profile in the standard instance that allows 2160p let an account without
  the right request in 4K, and the admin list showed a normal request.
  Requesting now checks the profile itself, the picker hides such a profile,
  and the admin list marks a request made with one.
- **Sample titles turned into real ones.** Once a TMDB key was set up, the
  sample requests every installation starts with pointed at real, unrelated
  titles. They have a number range of their own now. Without a TMDB key, the
  page of a real library title says what is missing instead of "sample title
  not found".
- **Switching to nexcrate removed another Nexview's webhook** in Radarr and
  Sonarr, because every entry had the same name. Nexview now goes by the
  address an entry calls: it never touches an entry calling another address,
  removes a former one of its own only once that address was dead twice, half
  an hour apart, and the webhook test no longer turns green on another
  Nexview's entry.
- **The migration assistant, once more.** A series Nexview knew only by its
  TVDB number showed "searching" instead of available after the switch; it is
  carried across now. The assistant recognises the backup it just wrote after
  a reload or in a new window, and without a nexcrate set up it answers `409`
  instead of `502`.
- **nexcrate's refusals arrived as a bare 502.** Requesting single episodes
  often failed with "bad gateway" although nexcrate had said why, for instance
  that the version still feeds Sonarr. Nexview now passes a refusal on as a
  refusal, translated by its code. A version counts as ready only when a
  request in it leads to a download, and the reason `fed_by_source` has a text.
- **The media server's copy of another title counted.** A series of a similar
  name showed "in library" where nexcrate held a different one. A media server
  copy now counts for a title only with evidence beyond the name, and never
  when it is plainly another title nexcrate holds.
- **Storage.** In Radarr mode a series Sonarr listed with files but without
  season sizes dropped out of the count without a word; its entry now stays
  and the log says why. A newly saved instance counts right away instead of
  after the next hourly sync. In nexcrate mode a title removed together with
  its files stops counting against anyone's quota, even before the media
  server has noticed.
- **Operator tools in Radarr mode.** The quality profile page crashed on a
  profile created through the API; a profile missing its resolution or source
  is refused with `422` when it is saved, instead of a `500` when it is
  distributed; a movie rating lookup Radarr rejected is no longer retried every
  few minutes; "all linked" is no longer claimed with no media server set up;
  a rejected Jellyfin password answers `401` instead of `502`; and the child
  account form says in your language when the age is missing.
- **Notifications.** A request approved automatically was announced on no
  channel until it became available; it is now announced once as approved, in
  both modes, also when it is handed over later. An ntfy target with its own
  topic is marked verified after a successful test. In nexcrate mode a channel
  message names nexcrate and the actual finding instead of "Radarr/Sonarr
  reports a problem".
- **Display.** The hint about approval follows the account's automatic
  approval for each media type; a paused or stuck download no longer shows as
  loading and stands as paused on the downloads page; the phone navigation
  wraps instead of hiding calendar and search, and the header fits 320 pixels;
  the trending badge says "Trending"; dashboard findings about a version name
  it; and in nexcrate mode the title header tells "partly there" from
  "missing", and a movie keeps counting as there while an upgrade loads.
- **During an outage the title page forgot what it knew.** When nexcrate,
  Radarr or Sonarr restarted, a requested title showed "Not requested" with a
  request button, and with nexcrate gone entirely pages waited up to 24
  seconds. The title page, the extra versions, lists and the season view now
  keep the last known state with a note and ask again every 20 seconds until
  it is confirmed; a page someone waits on gives up after 4 seconds in
  nexcrate mode. In Radarr mode the calendar shares the library's outage lock
  and names the service that is down, both of them if both are.
- **Deferring did not hold.** A request deferred because the account was full
  came back after half a minute to a minute and a half, with a second "new
  approval request" on every channel. It now stays deferred until there is
  room, and deferred requests come back one at a time, each exactly once.
- **Smaller things from the last run.** A stuck import no longer shows the
  requester "Loading 100 %"; "Partly loaded" also shows when only some aired
  episodes are there, monitored or not, in both modes, and a season that has
  not aired yet no longer counts as missing; the line under "Request now" says
  that the request waits for approval when it will; a series nobody has asked
  for offers "Request" instead of "Request a season"; and a waiting reason
  that names no quality no longer shows empty brackets.

## 0.35.2 – 18.09.2026

A repair for Jellyfin: movies inside a collection are read one by one again.

### Fixed

- **Jellyfin hid movies inside collections.** With "Group movies into
  collections" switched on in Jellyfin, Jellyfin answered Nexview with the
  collection instead of the movies in it. Nexview stored "Alien Collection" as
  a movie and missed every movie inside, so Jellyfin seemed to have far fewer
  movies than Emby or Plex with the same library, and *Compare servers* listed
  them as missing. Nexview now asks for every movie on its own, and a
  collection is never stored as a movie. Run *Sync now* once for Jellyfin to
  read the library again. Emby was not affected, it only groups when asked to.

## 0.35.1 – 17.09.2026

A repair to 0.35.0: a disconnected media server no longer appears in the
comparison table.

### Fixed

- **A disconnected media server still showed up in *Compare servers*.** Its
  library stayed in the database after disconnecting, so the table showed it as
  a column with its old state, and everything that had changed since counted as
  a difference. The comparison and the reconciliation findings now only count
  connected servers. Disconnecting removes that server's library, and the next
  sync clears what earlier versions left behind.

## 0.35.0 – 17.09.2026

When several media servers disagree, Nexview now shows which titles differ,
where their files are and what each server identified them as, and fixes a
wrong match on the server with one click.

### New

- **Compare servers title by title.** *Statistics & analysis → Library →
  Compare servers* lists every title with one column per media server:
  present, missing, listed under a different ID, or the file is there but the
  server identified it as another title ("Listed in Jellyfin as …"). A tile per
  server counts its movies and series, so a library that is really smaller
  stands apart from one that is only matched differently. Views for
  differences, different IDs, year conflicts, titles without an ID and titles
  only in Radarr/Sonarr each come with steps to narrow the cause down. A row
  opens the IDs and file paths on each server, and the search finds paths too.
- **Rematch a title on the server itself.** Rows where a server disagrees carry
  a *Rematch* button. Pick the right title from the IDs already in the row,
  with the one from the file name suggested, and Nexview matches the title
  again on Plex, Jellyfin or Emby by its TMDB or TVDB ID, never by name.
  Afterwards it asks the server twice and says so when the server did not keep
  the fix. This is the only place where Nexview writes metadata to a media
  server, and it only runs on click.
- **"View" on reconciliation findings leads to the titles.** The four findings
  about differing sources opened the media server settings, where none of the
  titles appear. They now open the comparison, set to the matching view.
- **Sign in to a connected media server again.** *Settings → Services → Media
  server* checks whether each server still accepts the stored access and shows
  "Access denied" instead of "Connected" when it does not. *Sign in again* on
  the server's card replaces only the access; the connection, linked accounts
  and settings stay. Until now the only way was to disconnect.

### Changed

- **Titles on several servers are matched by every ID.** The count of titles
  missing from one of several servers compared TMDB IDs only, so a title listed
  under another ID counted as missing on both sides (#10). Nexview now matches
  by TMDB, TVDB and IMDb, by an ID in the file path, and titles without any ID
  by title and year.
- **Library reads keep the file paths.** Each title keeps the path of its files
  (movies) or its folder (series). Plex lists series without their folder, so
  those are looked up when a row is opened.

### Fixed

- **The "access expired" banner always offered the Plex sign-in.** It named no
  server, also when Emby had rejected the access. It now names the server and
  offers its sign-in, and for an administrator the server connection is renewed
  along with it.
- **"Sync now" failed silently for Jellyfin and Emby.** The error only showed in
  a section those servers do not have; it now appears at the button.
- **Plex movies with two TMDB IDs were read with the second one**, which could
  make a correctly matched movie look wrong. The first one counts now.

## 0.34.0 – 14.09.2026

A movie that is part of a collection now shows the rest of it on its page.

### New

- **Movie pages show the other movies of their collection.** When TMDB lists a
  movie as part of a collection, its page shows the other movies of that
  collection in a row below the cast, in release order. Each card says whether
  a movie is already there or requested, and its cart requests it like any other
  title, with the same choice of quality profile, folder and 4K. Movies an
  account's age limit hides stay hidden here too. TMDB keeps collections for
  movies only, so shows get no such row.

## 0.33.1 – 13.09.2026

A fix for the update that 0.33.0 announces.

### Fixed

- **"Apply" stayed locked when a profile only needed an update.** In
  *Settings → Services → Quality profiles → Distribute*, the button only worked
  when an instance was added or removed, so an "Update available" could not be
  applied there. It now writes the profile again on every ticked instance that
  is out of date, and says so first.
- **Writing again could overwrite changes made by hand without a warning.** When
  a ticked instance carries such changes, the dialog now says that they will be
  lost, also when you only add another instance.

## 0.33.0 – 13.09.2026

Quality profiles now do what the wizard says: "Satisfied early" really stops,
"As recommended" follows the ranking of the TRaSH Guides, and a new state of the
guides reaches Radarr and Sonarr even when only detection rules change.

### New

- **New TRaSH rules reach your instances.** Until now a new state only arrived
  where scores changed. Changed detection rules stayed behind, and every
  profile showed "Up to date". *Settings → Services → Quality profiles* now
  compares the rules of each custom format too, shows outdated ones as "Update
  available", and *Write again* brings them up to date. A custom format applies
  to every profile on its instance, so Nexview only replaces formats whose rules
  exactly match a TRaSH state it knows. Anything changed by hand or by another
  tool stays and is named.

### Changed

- **"As recommended" follows the ranking of the TRaSH Guides.** Profiles without
  German put every quality into one group, so a WEB release was never replaced
  by the Blu-ray the guides rank above it. They now keep the guides' order and
  cutoff. German profiles stay one group, as the guides define them.
- **"Take what is there now" upgrades to the target resolution in every
  profile.** Without German, smaller resolutions sat in the target's group and,
  with no resolution scores in those profiles, were never replaced. They now
  rank below the target, as in the guides' alternative profiles. In Sonarr remux
  profiles the smaller fallback is a remux as well.
- Profiles written by an earlier version show "Update available" after the
  update. Nothing changes in Radarr or Sonarr until you write them again.

### Fixed

- **"When is a film good enough?" had no effect.** "Satisfied early" now stops
  upgrades once the target resolution and the required language are there.
- **Nexview took its own language formats for foreign ones** and warned about
  different rules after writing, because Radarr adds a field when reading them
  back.
- **The notice about a newer state of the guides stayed** after fetching it,
  until the next daily check.

## 0.32.0 – 13.09.2026

Invitations now bring people all the way in, media server access included, and
downloads that get stuck in Radarr or Sonarr get a page that says why and what
helps.

### New

- **Invite someone with a wizard.** *Settings → Users → Invite someone* asks for
  the e-mail address, what the person gets access to, their role, quotas, 4K
  and whether they see the house rules. Every switch is checked against the
  rules of the installation while you set it; a locked one says why. The link
  goes to that address, is valid for seven days and works once. The wizard also
  shows it right away, so you can pass it on yourself, by messenger for example.
- **Invitations create access on Jellyfin and Emby and share Plex libraries.**
  Pick one or more media servers and their libraries in the wizard. On
  redemption, Nexview creates the Jellyfin and Emby accounts with the name and
  password the person chooses and only the libraries you picked, then checks
  what the new account really sees and locks it if that differs. For Plex, the
  person signs in with their own Plex account and gets the chosen libraries
  shared. If a server fails, the invitation stays open and the next attempt
  picks up where it stopped; a missing Plex share can be sent again with one
  click in the list of invitations.
- **A guided onboarding for invited people.** The link opens a few steps: what
  is included, name and password, the Plex sign-in if Plex was chosen, and the
  house rules. Whatever no longer applies on redemption, because the setup
  changed in the meantime, is left out, and the administrator is told.
- **Stuck downloads get their own page.** *User menu → Downloads*, for
  administrators, lists every download that Radarr or Sonarr cannot import or
  that has stalled, with the reason in plain words, from a missing remote path
  mapping to an archive that still needs unpacking, and the buttons that fit:
  check again, import manually, remove, or remove, block and search again. What
  is still downloading is listed below. It all goes through Radarr and Sonarr,
  so every download client they use is covered without further credentials.
- **An optional automation for recurring download problems.** Off by default.
  For reasons where another release helps, Nexview removes the download, blocks
  the release and searches again, at most twice a day per movie or episode, and
  notifies you when a title keeps getting stuck. Every automatic step is listed
  on the page.
- **Deleting an account can take its media server access along.** The delete
  dialog lists the person's Jellyfin and Emby accounts and their Plex share.
  Only what a Nexview invitation created is preselected. On Plex only the share
  of this server is removed; the friendship stays. An account that manages a
  server is never deleted, and if a server fails, nothing is deleted at all.

### Changed

- **The account dialog asks the same rules as the invite wizard.** A switch that
  has no effect for the account's role or the setup is locked and says why,
  instead of being saved and quietly ignored.

### Fixed

- **The last administrator could be demoted to approver**, which left the
  installation without an administrator. That is refused now, as demoting to
  user already was.
- **An open invitation lost against automatic account creation.** With accounts
  created automatically on sign-in through a media server or OIDC, a person
  with an open invitation who signed in that way got a plain account without
  the invitation's role and quotas. The invitation now takes precedence; through
  OIDC only when the provider confirms the address.
- **Expired links are cleaned up again.** The clean-up for used and expired
  invitation, verification and password links existed but was never started.
  It now runs at start and once a day.
- **Opening the dashboard in two tabs at once logged an error.** Both requests
  tried to store the same "seen" entry; the second failed with HTTP 500 and a
  traceback in the log. Marking findings as seen is safe against that now.
- **Five checkboxes showed the browser's blue** instead of the Nexview accent:
  delete account, API token and three OIDC options.

- **An approver who is not an administrator could only approve into the
  default folder.** With "the approver picks when approving" set, the approval
  dialog showed a single folder and a single quality profile, the defaults, to
  anyone but an administrator, so every approval landed there. The server would
  have taken any valid choice; the list it sent just never offered one. The
  same happened when an approver requested something themselves: the form
  offered the default only, and a different pick sent anyway was quietly
  replaced. Approvers now choose freely, exactly like administrators, also
  where the operator has set a fixed folder. It slipped through because the
  tests for this path ran as an administrator, and the one that ran as an
  approver sent the folder that doubles as the fallback.

- **Approvers did not see the 4K switch when requesting.** The server lets
  administrators and approvers request in 4K without the per-user checkbox,
  and already showed approvers a title's 4K state together with a request
  button. The request form, however, offered the Standard/4K switch only to
  administrators, so an approver without the checkbox could not pick 4K
  there, and for a title already in the standard library could not send
  anything at all. The form now follows the same rule as the server.

---

## 0.31.1 – 05.09.2026

A hotfix for web push: in 0.31.0 no device could subscribe, on any
installation.

### Fixed

- **Web push could not subscribe any device.** Nexview's own content security
  policy said `worker-src 'none'`, so every browser refused to register the
  service worker, which is the first step of every subscription, before the
  server was even asked. The page only said "Something went wrong"; the browser
  console named the rule. It slipped through because the Vite development
  server does not send the header at all, only the built app does. The policy
  now allows workers from Nexview's own origin, and a test guards the line. If
  you already pressed "Allow" in 0.31.0, there is nothing to do: the next time
  you open the page, Nexview completes the subscription by itself.
- **Chrome no longer flags the Home Screen meta tag as deprecated.** The page
  carries the generic `mobile-web-app-capable` tag alongside the Apple one,
  which stays because Safari still needs it.

## 0.31.0 – 04.09.2026

### New

- **Web push notifications.** Every account can subscribe its own devices under
  *Profile → Notifications → Web Push*: phone, tablet, laptop. Notifications arrive
  even while Nexview is closed, encrypted end to end and signed with a VAPID key that
  Nexview generates once and never changes. Which events reach the devices is chosen
  with the same switches as for e-mail; the first device turns them all on so the
  subscription does not run into a void. On iPhone and iPad, add Nexview to the Home
  Screen first; the page explains it. Requires https.
- **Installable as a web app.** Nexview ships a web app manifest and icons, so it can
  sit on a Home Screen or in a taskbar like an app. The service worker only handles
  notifications; it caches nothing.
- **Operators see subscribed devices** in *Settings → Notifications* next to the
  Home Assistant callbacks, by push service only, never the subscription address.

---

## 0.30.1 – 04.09.2026

Three fixes for the Jellyfin sync, all from Issue #7.

### Fixed

- **Played titles are fetched in one request per account, not page by page.**
  Jellyfin 10.11 evaluates the played filter over the whole library for every
  page, so the price is per request, not per title. Measured on the reporter's
  server: a page of 25 played episodes took 45 seconds, everything at once 25.
  Nexview asked for 19 pages, 17 minutes per account and per run, and the
  smaller pages it fell back to made every page dearer. It now asks once,
  without the total count and without image data, and waits up to three
  minutes for the answer. If the answer does not come, that account skips a
  round; the library is read regardless.
- **A failing played-episodes query no longer throws the whole library away.**
  Nexview asks Jellyfin which episodes the stored account has played, and only
  to mark series as started. When that one query timed out, the entire library
  read was discarded, and the card said "Not synced yet" for weeks although
  movies and series themselves arrived in three seconds. The library is now
  read regardless. Series keep the watched flag from the previous run instead
  of losing it, and the log names the query that gave up.
- **"Sync now" no longer runs alongside the hourly sync.** Pressing it during
  the hourly run started a second, identical sync in parallel: the same
  questions to the same server twice, and two runs writing the same rows. The
  button now waits for the running sync and reports its result. If that run
  failed for the server on that page, the button shows the error.

## 0.29.1 – 03.09.2026

A maintenance release for the Seerr migration wizard: it now speaks the
language you chose, all the way through.

### Fixed

- **The migration wizard mixed German into the English interface.** The hints
  it shows were built as finished German sentences on the server: the quota
  conversions on each account row, the gaps per area ("Seerr has no mail
  server configured"), the labels of the preview rows, the reasons a row was
  left out, and the list of what remains by hand in the final report. The
  English interface showed them unchanged. The server now sends an identifier
  and the numbers; the interface builds the sentence in its own language. A
  test keeps both language files complete and their placeholders identical.
- The wizard read a wrong field name for a person's own region from Seerr
  (`region` instead of `discoverRegion`), so nobody's personal region would
  have carried over. Fixed and measured against Seerr's source.

## 0.29.0 – 03.09.2026

Whoever runs Seerr and wants to switch used to start from nothing: every
account by hand, every quota a second time, Radarr and Sonarr typed in once
more. This version reads a running Seerr during first-time setup and takes over
everything that has a place in Nexview.

### New

- **A third way into the setup wizard: from a running Seerr.** Nexview reads
  the installation through Seerr's API with the key you paste, shows what it
  found area by area, and writes only what you tick: Radarr and Sonarr with
  their keys and folders, the mail server including its password, region and
  language, the house quota default, the block list, and the notification
  channels for Discord, Telegram, Gotify, ntfy and webhooks. Nothing is
  preselected. The key is never stored, and the wizard only ever reads from
  Seerr.

- **Accounts come along, ready to use.** One of Seerr's accounts becomes the
  owner, with a password you set in the wizard. For everyone else you tick who
  comes and pick a role per row; the default is user, and what the person was
  in Seerr stands next to it as a hint. Each account arrives with its display
  name, a username shaped from it, its count quota (Seerr's 0 means "no limit"
  and becomes exactly that), its personal region and language, its profile
  picture, and its Plex, Jellyfin or Emby identity. Plex people sign in through
  Plex as soon as the server is connected; everyone else sets a password via
  "Forgot password" or gets one from you.

- **Everything is written in one go, or not at all.** The wizard writes nothing
  until its last step. Then settings, block list, channels, owner and accounts
  land in a single transaction. If anything fails, the database stays empty and
  the wizard stays where it is; nothing is half done.

- **The media server is connected as the last step**, once the owner exists.
  Plex through the usual code at plex.tv, with the server Seerr used marked in
  the list; Jellyfin and Emby through address and administrator sign-in, with
  the address prefilled from Seerr. The step can be skipped and done later in
  the settings.

- **A report at the end** says what was written, how each person gets in, which
  rows were left out and why, and what remains to be done by hand.

### What stays behind, on purpose

- The request history. What sits in Radarr and Sonarr, Nexview shows anyway;
  only who asked would carry over, and no storage would be booked to anyone
  retroactively.
- Passwords, watch lists, per-person notification addresses, Seerr's override
  rules and its discover sliders. None of them has a place in Nexview, and the
  wizard says so instead of pretending.
- Seerr's own public address. It points at Seerr, not at Nexview.

### Changed

- Profile pictures from plex.tv and Gravatar are now allowed as image sources by
  the content security rules, so the wizard can show them before writing.

## 0.28.0 – 03.09.2026

### New

- **Rules decide requests, before the account setting applies.** A new admin tab holds an
  ordered list. Every rule is a handful of conditions joined by AND and one consequence:
  approve at once, or decline. Nexview walks the list from top to bottom and takes the
  first rule that matches; if none does, everything stays exactly as before.

  Conditions can be built from the type, the genre, the TMDB rating, the **number of
  votes**, the release year, the runtime, the original language, the age rating, the
  requested tier, and whether the title is already here in the other tier. That last one
  closes a gap that had no answer until now: the same film in HD and in 4K are two files
  in two folders, so nothing stopped a second copy. A rule can.

  Approving may additionally book the title to **house stock**, where it counts against
  nobody's storage quota. The item count still applies — that hangs on the request, not on
  the storage entry.

- **Three things no rule can override**, and none of them is a matter of ordering. The
  **age filter** acts when listing, not when requesting: what an account cannot see, it
  cannot request, so no rule ever gets to see the case. The **parents' decision** stands: a
  child's wish is not a request, and only once a parent approves does anything run. And the
  **requester's quota** is checked before the rules and wins even over a rule that would
  have booked the title to house stock — otherwise the same request would come out
  differently depending on the rule list, and a quota would stop being a limit.

  Administrators and approvers are exempt from rules altogether, exactly as they are from
  the block list, and for the same reason: the rules are their own decision.

- **A decline leaves a trace instead of a shrug.** The request is created in the declined
  state, carries the reason the administrator wrote, and says which rule decided. The
  requester is notified the same way a decision by hand would notify them. Per rule, they
  may be allowed to send it to an approver anyway — and then the approver sees a badge
  saying a rule had declined it, because that is information they should have rather than a
  hurdle they should not.

### Fixed

- A rule matching on genre names would have worked in one language and not the other:
  `genres` carries translated names. Genre numbers now travel with a title.
- TMDB reports a rating of 0.0 with zero votes, which is indistinguishable from a real
  zero. A rule saying "rating below 5, decline" would have caught every unrated title —
  and unrated means new. The rating is only read where somebody voted.
- The same applies to a series runtime: TMDB reports `episode_run_time: [0]` for some, and
  that means "we don't know", not "zero minutes". It now counts as unknown, as it always
  did for films.
- "View single titles" under your storage led to the profile menu instead of the storage
  tab, and the clean-up mail pointed at a tab name that does not exist.

---

## 0.27.0 – 02.09.2026

### New

- **Existing accounts can be taken over from a media server.** Whoever already runs Plex,
  Jellyfin or Emby already has the people. Until now an account came into being only when
  somebody signed in for the first time, and with Jellyfin and Emby it did not come into
  being at all: neither knows an e-mail address for an account, and without one Nexview
  cannot tell a new person from somebody who has had an account for years. Onboarding
  thirty people meant creating thirty accounts by hand, setting thirty passwords and
  passing them on, after which each person still had to link the server in their own
  profile.

  Nexview now asks the server for its accounts and shows them as a list. Nothing is
  preselected, and for every row the decision is the operator's: a new account, or a link
  to one that already exists. **Linking is never the default**, because a wrong link hands
  whoever controls that server identity the way into somebody else's Nexview account, and
  that must not happen by clicking past it.

  What the import writes is the account **and** the link, in one transaction. The link is
  the actual work: without it there would be an account nobody can get into.

  Three things it deliberately does not do. It does not guess who belongs to whom: across
  providers there is no reliable signal, Plex knows an e-mail address while Jellyfin and
  Emby know none, and the same person is often named differently on two servers. It does
  not offer a role, so an import creates plain users and never approvers or
  administrators. And it does not carry quotas over to an account that is merely linked,
  because those were set deliberately once.

  For newly created accounts the limits can be set for the batch: movies, shows and
  storage, each as house default, unlimited or a fixed number, plus a tick that creates
  them inactive. The three-valued form is the one used everywhere else, and for the same
  reason as in 0.26.2: `0` means "may request nothing", which is not the same as "house
  default".

- **The list says which accounts already exist, and under which name.** An entry in the
  assignment offers every Nexview account that has no link *for this provider* - not
  "no link at all". Someone who is already on Plex has to be offered at the Jellyfin
  import, or a second account is created for the same human, and Nexview cannot merge two
  accounts. Each entry names what it already hangs on, "jamie (Plex)" rather than
  "jamie", because on the second import that is the only hint there is.

### Fixed

- **The block list was only visible for Plex.** When an account is deleted, its
  media-server identity lands on a block list so that it cannot simply create itself again
  at the next sign-in. The list was shown for Plex only, with a reason that was correct
  until this release: with Jellyfin and Emby no account could come into being anyway, so a
  block there could not achieve anything.

  The import makes that assumption false. The list is now shown for all three. Reported
  after exactly this sequence: take over, delete, take over again, "access blocked" - and
  the list holding the entry was hidden.

  A blocked identity is refused by the import, and the row says so with a badge. Ticking
  it anyway and confirming once lifts the block rather than bypassing it: a block left
  standing would mean account and link exist while the sign-in is still refused, which is
  precisely the state this feature is meant to prevent. Lifting a block is written to the
  log.

### Security

- **The watcher over the owner account stopped at a folder boundary.** It checks from two
  sides: the route table, and the source. The source side read `app/routers` in full but
  looked outside it only for writes that go through the query layer, never for the
  ordinary one. Two lines in `services/tickets.py` were enough: a second administrator
  sent the owner a perfectly normal ticket, and came out of it as the only administrator
  left. All 2,491 tests stayed green.

  Both sides now use one and the same detection, over the whole backend. Fifteen places
  outside the routers came to light and were each examined by hand; none of them was a
  hole. Three are false alarms worth keeping: `email`, `username` and `parent_id` exist on
  more than one table, and a `setattr` can hit any object at all, so the watcher reports
  them rather than guess. Two of the exemptions carry a warning for whoever reads them
  next. `children.aendern` is harmless only because `ChildUpdate` is a closed model of six
  fields; give it `extra="allow"` some day and it becomes a write to every column of the
  user table. And unlocking child accounts from a ticket is harmless only because it
  *grants* a permission and never takes one away.

- **And its other half hung on seven hand-written field names.** A request can name a
  foreign account through a field in its body, and the watcher knew seven names it might
  carry. Four of them (`konto_id`, `kind_id`, `benutzer_id`, `benutzer_ids`) do not exist
  anywhere in the schema and never matched a thing; eight that do exist were missing,
  among them `parent_id`, `for_child_id` and `approved_by`. Exactly the kind of list this
  watcher exists to make unnecessary.

  The names now come from the database itself: every column with a foreign key to
  `users.id`, plus the plural form. That still leaves the case a name cannot cover, a
  field called `ziel` or `empfaenger`, so a third check looks for the grab itself,
  `db.get(User, ...)` in the handler. The watcher sees 17 addresses where it saw 8.

- **`secret.key` was readable by everyone.** Measured in the published image:
  `-rw-r--r--`, next to the database, in the directory an operator mounts from outside. It
  is the key the stored Radarr, Sonarr, TMDB and mail credentials are encrypted with. It
  is now created with `0600`, and tightened to it on **every** start, so an installation
  that has been running for weeks gets there too, not only a fresh one.

  Honest about the size of it: this is hardening, not a wall. Whoever can read `/data` can
  read `nexview.db` anyway. It helps in the case the encryption was built for, where the
  database travels somewhere without the directory around it.

  The backups inside the data directory stay plain SQLite files. Only the download is
  encrypted, and the README and the interface now say so instead of implying otherwise.

### Under the hood

- **An age filter could be lost from a list without a sound.** The age check itself is
  well tested and was never the problem; the problem was that nothing asked whether every
  list still calls it. Taking the filter out of the favourites list let a twelve year old
  see the FSK 18 title, and not one of 2,491 tests noticed.

  There is now a watcher that measures the result rather than the intention: an account
  limited to twelve, a catalogue of three titles, and every title-serving address called
  once. Two assertions per address, and the second one is what makes it work: the blocked
  title must be absent, **and the allowed one must be present**. Without that, an address
  answering with an error would have passed without ever serving anything.

  The first attempt was a source scan and failed its own counter-check, because the call
  to the filter stays in the code and an `if` in front of it only makes it unreachable.

- **A renamed column loses its data without a word.** Nexview has no numbered migrations;
  the start path compares the models with the file on disk and adds what is missing. That
  covers the common case and is well tested. It does not cover renaming, and it did not
  say so. Rename a column in the model, start as if updating: a new empty column appears,
  the values stay in the old one, the application shows a blank, and nothing is logged.
  The test suite cannot see it either, because every test starts from a fresh database.

  `tests/schema_abdruck.json` puts that in the diff, and the start now names every column
  the database still has and the model does not. It changes nothing on its own: deleting
  a column automatically is precisely the move that costs data.

- **Two click paths are now tested in a real browser.** Search, open, request, find it in
  the list; and a child wishes for something while a parent releases it. Both assert the
  outcome rather than that something is visible.

---

## 0.26.2 – 02.09.2026

### Fixed

- **The badge on the admin menu never went away.** It counted findings, and findings are
  states: "searching for over 14 days" is just as true tomorrow. So the badge sat on the
  same digit for good, even after somebody had looked, and a badge that is always lit is
  one nobody looks at any more. Reported by an operator whose badge had shown 1 for days
  with no way to acknowledge it.

  It counts unread now. Opening the dashboard sets it to zero; the findings themselves
  stay listed as long as they hold, because they are still true. What each administrator
  has seen is kept for them alone.

  Two things this had to get right. The menu polls the same endpoint once a minute, so
  merely asking must not count as seen, or the badge would clear before anyone looked at
  it; the page reports the visit, not the query. And a finding that bundles several cases
  wakes the badge again when it grows: the key stays the same whether one title hangs or
  five, so without that a single glance would have hidden every future deterioration.
  Deliberately only the count, not the other values, since figures like "for X days" or
  "X bytes" grow by themselves and would have switched the badge back on daily.

- **A storage limit of 0 turned itself back into "unlimited" on every restart.** Up to
  0.19 a `0` in a per account storage limit meant "no limit for this account". Since
  quotas became three valued it means the opposite, "may not request anything", and
  "unlimited" is `-1`. A one off step moved the old zeros across so nobody would be
  locked out overnight by a number they had set months earlier.

  That step had no way of telling that it had already run. The other three migrations in
  the database check their own data ("is there already a row in the target table?"); this
  one writes `-1` where it finds a `0`, and a freshly set `0` looks exactly like an old
  one. So it ran again on every single start. An operator who deliberately gave an account
  "may not request anything" found "unlimited" there after the next restart, with nothing
  in the log and nothing to point at.

  Nexview now keeps a migration book: a small table that records which one off step has
  run in this database. For an existing installation the entry is not guessed. It is
  derived from the state the database is in when it arrives, before the schema is brought
  up to date, because the schema update is what erases the traces. The column
  `storage_entries.arr_managed` shipped in the very same version as the migration, so a
  database that has it has been through a 0.19 start, and on that start the migration ran.

  **What this does not repair.** Wherever it already happened, the damage cannot be
  undone. In the database a rewritten `0` is the same `-1` as an "unlimited" somebody set
  on purpose, and the old step kept no record of which accounts it touched. Guessing would
  lock out accounts nobody wanted locked out. On the first start after this update, an
  installation that is affected gets one warning in the log naming how many accounts hold
  "unlimited" and could be among them. Nothing is changed automatically, and the warning
  stays quiet where nothing can have happened.

### Security
- **A guard that was meant to find the next unguarded door did not find it.** The test
  suite has several watchers that walk the whole route table and demand a decision for
  every address: who may call it, whether a child account may, whether the protected
  operator account is safe. To see whether they hold, a backdoor was built on purpose:
  an endpoint that switches off any account, taking its target from the request body and
  writing through the query layer rather than the object layer.

  It walked through all 2,482 tests without a single failure. Part one of the operator
  watcher missed it because no account id appeared in the path; part two missed it
  because its scan knew about attribute assignment but not about that write path. Three
  further watchers had holes of the same kind, and one of them had silently stopped
  seeing 90 modules.

  All four are repaired, a fifth now covers the whole backend instead of the routers
  alone, and every one of them carries a floor check: it fails if it did not actually
  look at anything. That was the real defect. A watcher that examines nothing is green
  forever, and nobody notices. Ten addresses the sharpened watchers reported afterwards
  were each checked by hand; none of them was a genuine hole.

- **Four dependencies moved up, and a check that will notice the next one.** The pins had
  aged in silence. OSV listed six advisories against `pyjwt 2.11.0`, seven against
  `python-multipart 0.0.20`, six against `cryptography 46.0.4` and one against
  `pydantic-settings 2.13.0`, and nothing in this repository had ever asked. Nexview now
  pins `pyjwt 2.13.0`, `python-multipart 0.0.31`, `cryptography 50.0.1` and
  `pydantic-settings 2.14.2`, at which point OSV reports nothing at all for any of the
  eleven pinned packages.

  The one that mattered most is CVE-2026-32597 in PyJWT, rated high: an unknown `crit`
  header parameter was accepted instead of refused. That affects every `jwt.decode` call,
  and Nexview makes three of them, on the session token, on the OIDC id token and on the
  sign-in cookie.

  **python-multipart parses differently from 0.0.31 on, and that can be visible from
  outside.** Three changes come with it. A `filename*` parameter (RFC 2231/5987) is no
  longer unwrapped: a part carrying both `filename` and `filename*` keeps the plain
  `filename`, and a part carrying only `filename*` now has no file name at all. Nexview
  never reads a file name's value, but its presence is what makes a part an upload
  instead of a text field, so a client that sends only `filename*` (the same goes for
  `name*`) is refused with 422 on all six upload endpoints where it used to get through.
  Browsers always send a plain `filename` and are not affected; a hand-written script
  against the API can be. A semicolon no longer separates query string fields, so
  `a=1;b=2` is one field and not two; Nexview has no endpoint that takes semicolon
  separated form data. And three size limits arrived: at most 8 header lines per part,
  at most 4224 bytes per header line and at most 256 bytes of multipart boundary, so an
  upload with a file name over 4 kB is refused with 400 where it used to go through. No
  browser or common HTTP library comes anywhere near the boundary limit.

  From now on every CI run holds `backend/requirements.txt` against api.osv.dev before it
  does anything else, and a hit stops the build. It does not warn: a warning that lets the
  build through is not read after the third time. If api.osv.dev is unreachable the run
  says so in plain words and carries on, because a build that a stranger's outage can
  knock over gets switched off within a week, and then nothing gets checked at all. Only
  `backend/requirements.txt` is covered; `requirements-dev.txt` and the frontend's npm
  packages are not.

  The tool's list of exemptions ships empty, and that is the point. Versions were picked
  so that not a single advisory is left standing anywhere, because every exemption is a
  claim that has to stay true, and one written to get a build green hides a real hole from
  whoever reads it next.

### Under the hood
- **Lists fetch their data in one go instead of row by row.** The pending requests list
  asked the database once per row for that row's rating: 157 queries for 144 rows, and it
  grew with the archive. It now needs 11. The user list dropped from 22 to 9, the
  dashboard from 42 to 25. The answers are unchanged, byte for byte, checked across 14
  address variants against a copy of a real database before and after.

  A scale in the test run keeps it that way. It does not ask whether the number is small
  but whether it grows: seed the data twice over, and not a single extra query is
  allowed. Arming it immediately turned up three more of the same kind that the targeted
  repair had missed, including one the first fix could not see because its test data
  happened to have no pending requests.

- **The database gives deleted space back on its own.** Expired cache rows were deleted
  but their pages stayed in the file, so it only ever grew: 172 MB of file for 32 MB of
  content, 81 per cent of it dead. The mechanism to reclaim it already existed and was
  used, but only on the copy that goes into a backup, never on the live file. It now runs
  once at startup to switch the file over, and afterwards a little at a time on the backup
  beat. On the measured database that is 180 MB down to 34 MB. A restored old backup
  heals itself the same way.

  While that beat moved off the event loop, it turned out it could now collide with a
  restore. Both take turns on a shared lock, and the restore left the event loop as well:
  it used to block every other request for as long as it ran.

- **A switched-off foreign key check could survive in the connection pool.** Connections
  are reused, and the setting that makes deletes cascade was applied when a connection was
  created, not when it was handed out. A test that switched it off and did not switch it
  back put that connection back into the pool, and whoever drew it next worked without 37
  of the 40 cascade rules. In the test suite this showed up as a deleted account leaving
  its tickets behind, three files away, with no visible connection. It is now set on every
  checkout, so the next forgotten setting cannot do damage either.

- **The build checks the Python code, and the test run stopped waiting for bcrypt.**
  The frontend had ESLint, TypeScript, three checkers of its own; the backend had 63,000
  lines and pytest. Ruff now runs as its own step and stops the build instead of warning.
  Honest about the yield: it found 426 messages and not one crash or security hole among
  them. The point is the roughly 400 rules that watch every line from here on. ESLint
  joined the build too, with its threshold at zero; its 20 warnings were fixed, not muted.

  Password hashing is deliberately slow, and the test run paid that price 2,482 times over:
  roughly 60 per cent of it was spent inside bcrypt. Tests now hash with a low cost while
  everything else keeps the full one, which is checked by its own test. The whole build
  went from 40 minutes to 7.

- **The release notes no longer travel with every page load.** The editorial texts behind
  "Everything that's new" were the single largest block in the language catalogue, 23.6 kB
  on German, and every visitor downloaded them before the first paint. They are read once
  by one administrator after an update, and normal users never see them at all: the banner
  and the window are admin-only.

  They now arrive on demand, and only when they are actually needed: when an administrator
  has an unread update, or when somebody opens the window from the About page. No call site
  was touched. The texts are merged into the same namespace they always lived in, so
  `whatsNew.entries` still resolves the way it did.

  The oldest of the six versions moved into `docs/wasneu-archiv.json` at the same time,
  where 0.15 through 0.22 already were. The archive lost the version range from its
  filename, because it gains an entry before every release and renaming it each time is
  churn. Together this takes the first load from 821.81 kB to 791.89 kB, and from
  240.41 kB to 229.78 kB compressed.

  The failure this could have caused is worth naming: since the language split there is no
  fallback language, so a text that arrives late shows its key instead. The banner would
  have been the victim, because it asks whether an entry exists before deciding to appear,
  and an empty answer reads as "nothing to report". It waits for the texts now instead of
  guessing. Checked in a browser, in both languages, including a language switch with the
  window open: no raw keys.

- **The settings are read once per request instead of up to eight times.** Every endpoint
  that needs them calls `load_settings`, and a page like the dashboard did so eight times
  over: eight round trips to the database, and one fresh derivation of the encryption key
  per stored credential each time. The answer is now kept for the length of a single
  request and thrown away the moment that same request writes a setting or a media server
  connection, so "save it and read it straight back" still sees the new value. Measured
  against a real database with `NEXVIEW_SECRET_KEY` set: one such request drops from
  10.7 ms to 1.3 ms. An installation that lets Nexview generate `data/secret.key` gains
  more than that, because deriving the key read that file from disk every single time.

  Two consequences worth naming. A request that waits on the network in the middle now
  works with the settings it started with, and that is the better half of the trade: a
  request that changes its mind halfway through is its own kind of inconsistency. The one
  place where the age of that answer really matters, the library sync checking whether its
  media server is still connected, asks the database directly and says so.

  And the encryption key is derived once per process, so a `secret.key` replaced from
  outside while Nexview runs takes effect on the next restart rather than at once. That is
  not a loss. A key changed under a running service makes every stored credential
  unreadable anyway; this way they stay readable until the restart, and restoring a backup
  forgets the derived key on its own.

---

## 0.26.1 – 01.09.2026

### Fixed

- **"No description available." on titles that do have one, just not in your language.**
  TMDB keeps the plot separately per language and has no fallback of its own for that
  field: where the translation is missing, the answer carries an empty text rather than
  the English original. Nexview took it at face value and printed the placeholder, while
  themoviedb.org showed a full plot on the very same page.

  It hits exactly the titles people look at first. Measured against the cache of a
  running installation: 64 of 454 titles carried no description, and 29 of those came
  out this year, which is what the catalogue and "What to watch?" put at the front.

  Where the configured language has no text, Nexview now fetches the English one and
  shows it without further comment. The extra request only happens for a title whose
  description is actually empty, so a page where nothing is missing costs nothing, and
  the answer is remembered for a week. "No English text either" is remembered too,
  because otherwise the same fruitless request would run on every page view; a TMDB
  outage is not, because otherwise a single hiccup would mean a blank card for a week.
  Nothing to configure.

  **Episodes get the same treatment**, where the gap is wider still: a season that has
  just started often carries an English text on every episode and a translated one on
  none. One request covers the whole season rather than one per episode, and a season
  that misses nothing makes none at all.

  The release calendar needed no change. Its upcoming titles come through the same
  place and are covered along with everything else; the entries from Radarr and Sonarr
  carry those servers' own text, which is a different source and not this fault.

  Reported in [#6](https://github.com/DerKezorm/nexview/issues/6).

- **A series TMDB has no TVDB id for is no longer simply refused.** Sonarr adds series by
  their TVDB id, Nexview derived that id from TMDB, and for new titles TMDB regularly does
  not have it yet. The answer was "TMDB does not have a TVDB id for this series yet", which
  read like "wait a few days" and was often not what was going on at all.

  Nexview now asks Sonarr, which knows the same series through its own search. Sonarr
  carries the TMDB number on nearly every series, so where one hit carries the number that
  was requested, the match is certain and nothing is asked: the request goes through as if
  nothing had been missing. Measured against a real instance, that settles it outright for
  one in four of the affected titles.

  Where it is not certain, the suggestions are put up for a person to choose from, the way
  Seerr does it. Nexview does not guess here, and the measurement says why: for "Still
  Water" (Thailand, 2026) Sonarr offers "Still Waters" (Wales, 1995), one letter apart and
  an entirely different show. Matching on title and year would have added it. What the
  request was actually for now sits above the list with its poster, year and plot, which
  is what makes that difference visible. Nothing is preselected.

  Under the list stands what is going on when none of them fit, and it says something
  different for a series that started last week than for one from 1978, where "try again
  later" would be an empty promise.

  Two boundaries sit in the server rather than the interface. The chosen id is checked
  against the same search before it is accepted, because a freely chosen TVDB id would be
  a way past TMDB and therefore past the age restriction. And accounts with an age limit,
  child accounts among them, get the explanation rather than the choice, for the same
  reason.

  Reported in [#5](https://github.com/DerKezorm/nexview/issues/5).

- **A series that failed to be added no longer stays behind in Sonarr.** Adding a series
  and switching its season on are two calls. When the second one failed, the request was
  marked failed and the series stood in Sonarr anyway: no season, no file, and nobody
  knew where it came from. Found while testing the above, against a real instance, with a
  TheTVDB entry that carries no seasons at all.

  What the failed call created is now taken back. Only that: a series that was already in
  Sonarr is never touched, because in that case Nexview attaches itself to the existing
  entry rather than adding one, so it never reaches this path. A timeout is left alone as
  well, since it does not mean nothing happened, and the status sync clears those cases up
  by itself. Files are kept, unlike cancelling a request: the series is seconds old and
  realistically has none, but the folder may be older than the series, and somebody who
  put episodes there by hand should not lose them over a request that never came to be.

- **Seasons that appear later now count against the person who asked for them.** Ticking
  "also future seasons" is a promise: keep this series coming, and I will carry it. The
  storage accounting did not read it that way. Somebody who requested a whole series was
  charged for every season that turned up afterwards, while somebody who requested season 1
  and ticked the box was not, and those seasons fell to the house instead. The same wish,
  two different answers, depending on which button had been pressed.

  The two quotas answer different questions, and both now answer consistently. The **count**
  quota counts wishes: a season nobody asked for individually costs no further slot, because
  at request time nobody can say how many there will be. The **storage** quota counts bytes,
  and those exist once the season is downloaded, so they land on the account of whoever
  ticked the box. The wording next to the tick box says this now instead of the opposite.

  What this cannot tell apart: whether a season is genuinely new or was simply switched on
  by hand in Sonarr. Both go to the same person. Measured against a real library, the second
  case is rare, because seasons nobody requested stay unmonitored and never download by
  themselves.

- **Cancelling a failed request threatened to delete files it was never going to touch.**
  The confirmation always announced that the title would be removed from Radarr or Sonarr,
  that the quota would be freed, and that any downloaded files would go with it. For a
  failed request none of that is true: it never got as far as being added, so there is no
  entry to remove, and a failed request costs no quota to begin with. Reported by an
  operator who found series in that list which he had long since downloaded, with the
  warning pointing at their files.

  The dialog now says what actually happens, and the warning about files only appears
  when there is something to delete.

- **Five log lines still arrived in German.** The rule that the log is English throughout
  is kept by a test, but that test reads the fixed texts in the source, and those are
  English. A line like `logger.info("... %s", error)` passes it and writes German anyway,
  because the messages of Nexview's own errors are German: they are the fallback for the
  interface when a translation is missing. That is how an operator in Romania came to read
  "Der Jellyfin-Server hat auch auf kleine Abfragen (25 Titel) nicht rechtzeitig
  geantwortet." Four more of the same kind sat in the media, watch, watchlist and calendar
  modules, and a fifth turned up in the quality profiles when the new guard first ran.

  The guard reads the source and reports any error object handed straight to the log inside
  an `except` for one of Nexview's own error types. Log lines without a code now also name
  the HTTP status, so "TmdbError" alone no longer hides whether it was a 404 or a 429.

- **A warning about waking sleeping episodes would have crashed instead of warning.** The
  Sonarr module used a logger it never defined, so the line raised a `NameError` whenever
  it came up. It only comes up when switching a series on wakes previously monitored
  episodes without a file, which is rare enough that nobody hit it. Every other module was
  checked for the same mistake; there was none.

---

## 0.26.0 – 01.09.2026

### New

- **The account that set this server up can no longer be thrown out by a second
  administrator.** Until now all administrators were equal, so appointing one also handed
  them the power to remove the first: switch the account off, demote it, delete it. The
  only brake protected the *last* active administrator, which is too late, because as
  long as a second one was around, anyone could remove anyone. Setting somebody else's
  password was the worst of the five ways in and had no brake at all: a second
  administrator did not have to throw the first one out, they set a password and *became*
  them, with their access keys and their child accounts.

  Exactly one account now carries an **Owner** badge in *Settings → Users*. It is a flag,
  not a fourth role, and it grants its holder nothing: no automatic approval, no larger
  quota, no power over anyone else's access. It says only what *others* may not do with
  that account, and the buttons that would have done it are greyed out with a sentence
  saying why. A new installation gives the flag to the account from the setup wizard, an
  upgrade to the oldest active administrator; if there is no active administrator at all,
  the user list says the flag is unassigned instead of quietly appointing somebody.

  **Handing it over** is the owner's alone, under *Profile → Security*, and only to an
  active administrator. There is no way back: afterwards the previous owner is an
  ordinary administrator, as removable as anyone else, and the confirmation says so. Two
  ways around all this are shut as well. Switching off the owner's last remaining way in
  (their sign-in provider or media-server link) is refused even for an administrator who
  could repair the damage afterwards, because for this one account that repair is exactly
  what they may not do. And restoring an older backup no longer carries the flag along,
  which would otherwise have undone a handover through the time machine.

  **If the owner locks themselves out**, `NEXVIEW_BETREIBER=<username>` at startup puts
  the flag back, with one line in the log; then the line comes out again, because while
  it is set Nexview refuses a handover in the app rather than silently undoing it on the
  next restart. The README spells out the boundary: this protects against a second
  administrator, not against somebody with access to your server.

- **House rules: a text you write, and a § button for everyone else.** What may be
  requested, how long titles stay, whom to write to when something is broken. Until now
  that lived in a message somebody sent once and nobody could find again. You write it
  under *Settings → House rules*, in a text field with a toolbar and the finished page
  rendered live beside it, images included. Everyone else reaches it through a round §
  button in the bottom right corner, with a dot on it while they have not read the
  current version, and permanently through a link in the footer. Ticking it off makes the
  button disappear; the footer link stays.

  An **overview** lists who accepted, who declined and who has not decided yet, with a
  filter by state. **Declining has no technical consequence**, deliberately: it is
  information for you, and you decide what to do with it. An automatism would lock
  somebody out on a misclick, and nobody would notice. Administrators are exempt
  everywhere, no button, no dot, no row in the overview, because they write the rules;
  child accounts never see them at all. Both boundaries sit in the server, not only in
  the interface.

  A draft stays invisible until you publish it, and "everyone has to read it again" is a
  tick box rather than a side effect of saving, so a corrected typo does not put the
  notice back in front of the whole house. The images live in `data/hausordnung/`, which
  the built-in backup already carries and which the README now lists. Only uploaded files
  can be shown: an image loaded from a foreign address would report every reader's
  address to a third party.

### Fixed

- **Providers signing with ES512 or Ed25519 could never sign in: nobody could.** Nexview
  accepted ES256 and ES384 but not ES512, and no EdDSA at all. Pocket ID lets an operator
  pick either. Anyone who did got "the provider's identity token could not be verified" on
  every single attempt, and the log said only that the algorithm was not allowed, which
  reads like a broken provider, not like a missing line in a list. Both are accepted now.

- **A signed `userinfo` response was silently thrown away.** Authelia and Zitadel can
  return that endpoint as a signed JWT instead of plain JSON. Nexview checked "is this an
  object", found a string, and carried on as if no address had arrived, so the bridge to
  an existing account was never entered, with nothing in the log pointing at the cause. A
  signed response is now verified against the same published keys, issuer and audience as
  the ID token, and only then read.

- **A stranger could lock every user out of signing in through a provider.** The sign-in
  throttle counted on the provider, not on the person: one counter for everybody. Ten
  failed callbacks, no account and no password needed and just a browser, and nobody could
  use that provider for fifteen minutes, repeatable indefinitely. The same thing happened
  by accident after a mistyped client secret: the tenth honest attempt shut the door for
  the whole house, and because nobody could succeed during the lockout, nobody reset the
  counter either. The throttle now counts on the person where there is one, and on the
  address otherwise.

- **A link to a provider that no longer exists counted as a way in, and the whole
  lock-out guard fell silent.** Links are deliberately kept when a provider is deleted, so
  that re-adding the same one finds everything in place, and changing a provider's address
  leaves them behind too. But the check for "would this account still get in?" counted any
  other link without asking whether there was still a provider behind it. Anyone who had
  ever deleted, switched off or moved a second provider had no protection left for the
  affected accounts: no confirmation, no owner guard, and nothing in the log. Only links
  to a provider that exists and is switched on count now.

- **Switching a provider off, changing its address, or replacing its credentials went
  around the lock-out guard.**
  Deleting a provider is refused when accounts would lose their only way in, and refused
  outright when it would lock out the owner. Both of those could be walked around with one
  click: switching the provider off answers 404 on the sign-in routes, a new issuer
  address detaches every existing link, and a wrong client secret makes every token
  exchange fail with `invalid_client`, worse than the other two, because the correct
  secret never leaves the database and cannot be restored from inside Nexview. For an account without a usable password that is
  the same as deletion. Both now go through the same guard as deleting, with the same
  confirmation and the same line in the log.

- **The sign-in cookie did not carry `Secure`, and `NEXVIEW_COOKIE_SECURE` did not reach
  it.** It holds `state`, `nonce` and the PKCE verifier, and when linking also the user
  id. Without `Secure`, someone on the network could set their own signed cookie over
  plain http on an HTTPS installation, and whoever slips their own sign-in run into
  somebody else's browser signs that person into *their* account. It now follows the same
  rule as the session cookie, "auto" by default, so a plain-http installation is
  unaffected.

- **An identity token issued for a different application was accepted.** When a provider
  names several audiences, the specification requires an `azp` claim saying which
  application the token is actually for, and Nexview never looked at it: it only checked
  that its own client id appeared somewhere in the list. Both Keycloak and authentik let
  an operator add extra audiences with a couple of clicks, so this was a misconfiguration
  away rather than an attack away. It is checked now.

- **A provider whose description names no `userinfo` endpoint failed silently.** Nexview
  skipped the question without a word, and the operator later saw only a refusal with no
  address, which sends them hunting through scopes while the real answer is that there
  was nothing to ask. The log now says so.

- **A name made of spaces passed for a name.** The length check counted characters, so
  three spaces were three characters and got through, and what ended up stored was an
  empty string: a button with no label on the sign-in page, and with an empty client id
  every sign-in failing at the provider while the "check connection" button still reported
  green. Fields are trimmed before they are measured.

- **A confirmation could vouch for an address it never meant.** Where the ID token and
  `userinfo` disagreed about the address, Nexview took the one from the ID token together
  with the confirmation from `userinfo`. The bridge to an existing account, which may
  only ever be crossed with a confirmed address, could then be crossed with an
  unconfirmed one. Contradicting sources now count as unconfirmed, with the reason in the
  log; the sign-in itself still goes through.

- **A child's wish could only be declined once the film had already arrived.** If a
  title turned up in the library while the wish was still waiting for a parent's
  decision (someone added it by hand, or a second Radarr instance fetched it), every
  attempt to release the wish failed with "already there". The reason could not change
  any more, so the only remaining button was "Decline": exactly the answer that tells
  the child the opposite of the truth, because it did get what it asked for. Such a
  wish is now closed as fulfilled, and the child sees "it's here" instead of "not this
  time".

- **A wish whose film arrived through somebody else's request stayed open forever.**
  Open wishes were only ever closed at the moment a request was *created*. If the wish
  came in while a download was already running, nothing ever closed it, and it then
  ran into the dead end above. The regular round now closes them when the download
  finishes.

- **Deleting a child account through the user API left its wishes behind.** The route
  cleared the children *below* an account, but not the account's own wishes when it was
  itself a child. On an upgraded database that leaves a wish pointing at a user who no
  longer exists, and the parent's wish list reads the child's name, so the whole list
  answered with an error instead of one broken row. On a fresh database the deletion
  failed outright. Both are fixed, and rows left behind by the old behaviour are
  cleared away at startup, with a line in the log saying how many.

- **Signing in through Authelia or Zitadel could never find an existing account.**
  Nexview read the identity from the ID token alone. By the OIDC specification only
  `sub` is guaranteed to be there; a provider may keep everything else at the
  userinfo endpoint, and those two do exactly that out of the box. Authelia calls
  putting the address into the ID token "a break-glass measure … on a best-effort
  basis". So no address ever reached Nexview, and the bridge to an existing account
  was not misjudged: it was never entered. Nexview now asks the userinfo endpoint
  whenever the provider advertises one, not only when the ID token lacks an
  address. Keycloak is the reason: it maps `email` and `email_verified` through two
  separate mappers with two independent targets each, so an operator can quite
  legitimately publish the address in the ID token and the confirmation only at
  userinfo. The ID token still has the last word where the two disagree, because it
  is signed and verified. The answer is discarded unless its `sub` matches the ID
  token, and a failing request falls back to "no extra information" rather than
  breaking a sign-in that would have worked without it.

- **A typo in the provider's own description could lock everyone out.** Asking the
  userinfo endpoint is optional by design: if it fails, Nexview carries on without
  the extra information. That promise had a hole. The guard caught `httpx.HTTPError`,
  but a malformed address (an unclosed bracket in an IPv6 host is enough) raises
  `httpx.InvalidURL`, which does not inherit from it. The exception escaped and took
  the whole sign-in with it, including sign-ins that would have worked before the
  question was ever asked. The guard now catches everything and logs the exception
  type, so a mistake in Nexview's own code still stands out from a provider that is
  merely unreachable.

- **One slow provider could make every sign-in in the house slow.** The question to
  the userinfo endpoint is asked on every sign-in and shared the ten-second limit
  used for everything else. A provider that hangs instead of refusing therefore added
  up to ten seconds to each sign-in, for an answer that may never arrive and is not
  needed. The optional question now gives up after five seconds. The token exchange
  keeps its ten: without it there is no sign-in at all.

- **An OIDC sign-in could end in an error page instead of a message.** With
  automatic account creation switched on, a provider that reports
  `email_verified: false` (the factory setting at authentik, Keycloak and Pocket
  ID) and an address that already belongs to an account was enough: the bridge to
  that account stays closed - correctly - and the new account then ran into the
  unique index on the address. The exception travelled all the way up. It is now
  an ordinary refusal, with the same message as always on the outside and the
  reason in the log.

- **A refused OIDC sign-in said nothing in the log.** The person signing in got a
  deliberately vague message, and the log stayed silent, so an operator whose
  provider reports `email_verified: false` (the factory setting at authentik,
  Keycloak and Pocket ID) had nothing to go on. The log now names the reason, the
  issuer, whether an address arrived, whether the provider vouched for it, and
  whether an account with that address exists. The address is shortened to
  `ma***@example.org`: enough to recognise the case, not enough to turn a log file
  into a directory. What the operator learns there is deliberately not what the
  person signing in is told.

- **Approving a film that Radarr already held failed for good.** Before creating a
  movie, Nexview never asked whether Radarr knew it. For series that lookup has always
  existed. Radarr answers a second attempt with a plain 400 whose reason only reaches
  the log, so the request was marked "failed" and the operator was left guessing. This
  happens more often than it sounds: a second Radarr instance, a film added by hand, a
  database restored from another installation. The request is now linked to the entry
  that is already there and carries on as usual; if the file exists, the next round
  marks it as downloaded.

- **A failed request had no button left at all.** Approve and reject only appear while
  a request is waiting, cancelling was refused for "failed", and the interface has
  never had a delete button, so the request stayed in the list forever and the person
  who asked kept waiting for something that would never come. Failed requests can now
  be cancelled, which also frees the quota they were holding.

- **"Already in your library" and "already on the media server" arrived in German.**
  Both sentences were written straight into the response with no key attached, so the
  interface had nothing to translate and fell back to the German text, on an English
  interface too. They now carry a key and the title as a placeholder, and are written
  out in both languages. The same applies to the new message when a child's wish turns
  out to be already fulfilled.

- **"Searching for over 14 days" reported films that had not come out yet.** The rule
  only asked how long a request had been searching, never whether the title was
  actually available. Anything ordered months before its release was flagged as a
  broken indexer. It now counts from the later of the two moments, approved *and*
  released, and names the oldest title instead of showing only a number. Titles with
  no release date on record still count: without a date there is no way to tell that
  they are unreleased, and a genuine indexer outage on an older title must not go
  unnoticed.

### Changed

- **The approval list now says which child a request came from.** "From a wish by Lena"
  answers the question a decider would otherwise ask themselves: why an adult is
  ordering a children's film. Nothing about the permissions changes: the request still
  belongs to the parent, with their quota and their rules. The record behind this line
  had been kept since child accounts were introduced and was never shown anywhere.

- **The "test phase" notice above the storage quotas is gone.** The quotas have been
  running in real operation for a while; a warning that never goes away stops being
  read.

### Under the hood

- **The first visit is 47 kB lighter.** "What's new" carried thirteen versions in both
  language files while the window only ever shows the latest five, and eight of them were
  downloaded by every visitor and never displayed. They are archived in
  `docs/wasneu-archiv-0.15-0.22.json`. The bundle limit itself is unchanged; the
  headroom below it grew from 50 kB to 97 kB.

## 0.25.1 – 31.08.2026

### Fixed

- **Passwords could be guessed on two addresses that need no sign-in.** The sign-in
  brake named three doors where a password is checked. There was a fourth: resending
  the confirmation mail and correcting an unconfirmed address. Measured: 100 wrong
  passwords, 100 times 401, not a single 429, and the answer told the caller when a
  guess was right. Anyone able to reach Nexview from the network could try passwords
  for every account, the operator's included, without holding one of their own.

- **Access keys survived "sign out everywhere".** They take a second path through the
  sign-in that never asked whether the session was still valid. Somebody whose laptop
  was stolen locked the thief out of sessions but not out of keys. "Sign out
  everywhere" now revokes them and says so beforehand; a routine password change
  leaves them alone and points at where to revoke.

- **A slow Jellyfin or Emby no longer loses the whole library sync.** Every request to
  a media server had fifteen seconds, whatever it asked for. A library big enough, or
  a server slow enough, missed that, and because one missed page takes the entire run
  with it, the card read "Not synced yet." rather than "half done". Reported for
  Jellyfin while Emby on the same installation worked; both run the same code, the
  Jellyfin server was simply the slower of the two.

  Reported by [@ldoctoru](https://github.com/ldoctoru) in
  [#7](https://github.com/DerKezorm/nexview/issues/7). The two screenshots in that
  report are what made it findable: the card saying "Not synced yet." and a log line
  ending in `502 in 15011ms`: three attempts, three times the same figure, which is
  our own clock rather than the server's.

  The time limit is no longer a fixed number. Nexview now asks in chunks whose size
  the server decides: a chunk that misses its time is halved and the same place asked
  again, and what gets through is kept for the rest of the run. A library twice the
  size needs twice as many chunks, but each one fits. Nothing to configure.

  Timeouts also reach the log now, naming the request that died. Media servers were
  the only outward connection that stayed silent about it, so the report that started
  this could not be traced from the logs.

- **A silent Radarr deleted the whole storage accounting.** No answer meant no items,
  and everything the instance would have reported counted as gone. Measured: usage
  fell from 28 GB to 20, the house from 2 GB to 0, and because the rows were deleted,
  deletion deadlines and releases were lost for good. The rule from the status sync now
  holds here too: not answering is not a no.

- **Cleaning up several quality profiles at once forgot the ownership record** for all
  of them, including the ones the instance refused to delete. Those stayed in Radarr
  but counted as foreign here.

- **Sixteen error messages reached everybody in German**, whatever language they had
  chosen, among them the very first contact with Nexview: an expired invitation link.
  All of them are named now, so the interface can say them in the reader's language;
  the German sentence stays as the fallback. Media-server timeouts join them in this
  release.

- **An approver was told "new feedback" and then could not read it.** The bell led to
  an address that required an administrator, so the page said "there is no unanswered
  feedback". Reading is now open to approvers; answering is not.

- **Three pages showed their empty text when loading had failed:** your own requests,
  favourites, and a child's wishes. Somebody with twelve running requests read "you
  have not requested anything yet".

- **The bell sent two kinds of notification to the wrong page.** Where a click leads was
  answered in two places that disagreed; there is now one list, and it covers all 26
  kinds with no fallback.

- **A crash while drawing wiped the whole interface**, navigation included. The likeliest
  trigger is an update with a tab left open. There is a net now, with one visible way out.

- **The heart and the bin swallowed every failed click.** They report it themselves, where
  the eye already is, and a screen reader says it too. Deleting from the cleanup list
  failed silently for the same reason.

- **A child was shown TMDB's technical text.** The reason goes to the log instead.

- **A link to a conditional settings sub-tab always landed on "General".** On the first
  render the configuration is not loaded yet, so every sub-tab with a condition dropped
  out of the visible list and the fallback jumped away before the configuration arrived.
  `?unter=radarr` kept working, which is what hid the cause.

- **"Library touched" read "0 %" above "2 of 0 titles".** Without a stock the share is not
  zero, it is unknown, and a dash says that where a zero asserts something.

- **The health check in `docker-compose.yml` ignored `NEXVIEW_PORT`**, so following our own
  instructions produced a container that runs and counts as unhealthy. ESLint checked
  generated output and therefore always failed.

### Under the hood

- **Backups are now checked by what lives in the data directory**, not by a list of parts
  somebody remembered to name. `data/trash/` could have gone missing unnoticed: it had not
  been forgotten, it had never been asked about. Every name is now either archived or
  excluded with a written reason.

- **Five new guards**, each proven against a mutation: every literal `t('a.b')` exists in
  both languages (2,204 keys), no new error answer without a code, all 26 notification
  kinds know where their click leads, the v1 promise covers nested fields (252 instead of
  the top level), and a media server that only answers to small requests still delivers
  every title.

### Thanks

- **[@ldoctoru](https://github.com/ldoctoru)** for reporting
  [#7](https://github.com/DerKezorm/nexview/issues/7), with screenshots and a log
  excerpt, which is what turned "Jellyfin is not syncing" into something that could be
  measured. If you run into something, please open an issue; that is how this list
  gets shorter.

## 0.25.0 – 30.08.2026

### New

- **Sign in through an external provider.** Nexview can now hang off a sign-in service
  you already run — Authentik, Keycloak, Pocket ID, Google, or anything else that speaks
  OpenID Connect. A button per provider appears on the sign-in page; existing accounts
  link from the profile, and new people can be created automatically with the role and
  quota you set. Your password keeps working — the provider is added, it replaces
  nothing. Setup guides for the four common services are in the README.

- **An admin dashboard.** Everything operational used to be spread across thirty
  settings pages. There is now one place that says: three requests awaiting approval,
  Sonarr has not answered for two hours, the disk is 94 percent full, the last backup is
  overdue.

  Twenty checks run in the background, grouped into six areas. Every **finding** says
  not only what is wrong but **what follows from it**, and the button beside it lands
  exactly where you fix it — *Settings → Services → Sonarr*, not just “Settings”.

  The most valuable check is the quietest: requests that have been searching for over
  two weeks. In the interface “searching” looks like work rather than a standstill, so
  until now it only surfaced when somebody complained.

- **“Statistics” becomes “Statistics & analysis”**, with six tabs: requests, people,
  watching, library, services, operations. Each opens with the findings for its area and
  backs them up with figures.

  New under *library*: **source reconciliation**. Radarr manages the files, the media
  server plays them, Nexview bills them to somebody — and where the three disagree,
  errors appear that nobody looks for, because nothing is red anywhere. Titles with no
  identifier, year conflicts, files the media server never scanned in.

- **Live playback across every connected media server.** Who is watching what, on which
  device, how far in — and how hard the server is working for it.

  Transcoding has **three** states here, not two, and that distinction was measured
  rather than assumed: both Plex and Emby report a transcode while passing the video
  through untouched and only re-encoding the audio, which costs almost nothing. Only
  video transcoding is flagged red. Shown along with the reason and whether hardware
  acceleration is in play.

  Below that: how much gets watched and by whom, how the library grew over the last
  eighteen months, and how many streams ran at the same time.

- **A tile for Homepage, Homarr and friends.** `GET /api/v1/dashboard` answers with
  everything a dashboard tile needs in one call — open approvals, findings, library
  size, instance state. Ready-made snippets are in `docs/dashboard-tile.md`. It needs a
  token belonging to an administrator, and the guide says plainly what that means.

- **Links land where the thing actually is.** Settings and requests are now addressable
  down to the tab: `?reiter=dienste&unter=sonarr` and `?filter=failed`. Previously every
  link dropped you at the top of a page and left you to search.

- **How long people wait for an approval**, on the requests tab — as the median, so a
  single request somebody left lying for months does not distort the everyday picture.
  Alongside it, how long the oldest open request has been waiting.

### Changed

- **“Statistics & analysis” is now for administrators only.** Approvers could see the
  statistics page before. It now carries instance state, disk usage, backups and the
  source reconciliation — operating data, and deciding on requests does not require it.
  This also resolves a long-standing fault: the *Clean-up* tab was shown to approvers
  while the endpoint behind it had always been admin-only and answered 403.

- The disk breakdown separates **media**, **everything else** and **free**. “Used versus
  free” would be a half-truth: backups, photos and the operating system live on the same
  disk, and only media can be cleaned up through Nexview.

## 0.24.0 – 30.08.2026

### New

- **Serve Nexview under a sub-path.** Set `NEXVIEW_URL_BASE=/nexview` and Nexview lives at
  `https://example.com/nexview/` behind your reverse proxy — the setup that simply did not
  work before. Both common proxy styles are supported, passing the path through unchanged
  *and* stripping the prefix; the sign-in cookie, images, downloads and the API docs all
  follow the prefix. Unset means the root, exactly as before. Copy-paste examples for
  nginx, Caddy, Traefik and Nginx Proxy Manager are in the README under *Behind a reverse
  proxy*.
- **The public address suggests the prefix and warns when it is missing.** That address
  goes into every link Nexview sends — invitations, confirmations, password resets. The
  setup wizard and the address settings now prefill it including the sub-path, and show a
  warning when a hand-typed address lacks it; those links would otherwise lead nowhere,
  silently.
- A permanent browser test exercises sub-path operation on every release — sign-in,
  reload, deep links — through a real proxy in both styles.
- **The profile store can travel.** Settings → *Services* → *Quality profiles*: save the
  store as one file — recipes and names only, no credentials — and read it back in on a
  fresh installation. Nexview recognises its own copies on the instances by name and
  adopts them with their id; a preview shows what would happen first, and nothing is
  written to Radarr or Sonarr in the process. Without this, a fresh Nexview pointed at
  the same Radarr stood before its own profiles as before strangers — and cleanup would
  have flagged parts of them as unused.
- **Two instances, one download category — now warned about.** When two Radarr or Sonarr
  instances share a category in the download client (or run without one), each grabs the
  other's downloads: requests hang, files land in the wrong library, and no error appears
  anywhere — so the search starts at the network. Radarr cannot warn, it does not know
  the second instance exists; Nexview does, under Settings → *Services*. Dismissible for
  setups that share on purpose; a third instance on the same category warns again.

---

## 0.23.0 – 29.08.2026

### New

- **Quality profiles, built from the TRaSH Guides.** Settings → *Services* → *Quality
  profiles*. Radarr and Sonarr decide what to download by quality profiles made of custom
  formats and scores; whoever can operate that does not need Nexview for it. So Nexview
  asks about the **purpose of the profile** instead — what resolution should end up on the
  shelf, how good the source has to be, which audio tracks are required — and builds a
  complete profile from the answers, then writes it to as many instances as you like.

  The wizard branches on its first question. **Simple** is six questions and 53 custom
  formats. **Detailed** adds three steps about audio, video and release groups, and lands
  at 109. The simple path is the detailed one *without answers*: both build the same base,
  and the extra questions only put more groups on top — so a profile made before this
  release still matches after it.

  No invented numbers. Every score comes from the guides. Three of their groups were
  measured and **dropped** because they carry nothing but zeros; a question that changes
  nothing is a lie.

- **Inventory: what actually lies on your instances.** Everywhere else Nexview shows only
  what it made itself. Here it shows everything, including profiles it never touched —
  because a foreign profile holding a name, or blocking a delete, was invisible and left
  you searching in Radarr.

  Radarr refuses to delete a profile that is in use **without saying who uses it**; the
  cause turned out once to be a collection nobody had thought of. All three holders are now
  named: media, import lists, collections. Media on a bound profile can be **moved to
  another profile** first — the files stay where they are, only the assignment changes —
  and then the profile is free.

- **Adopt the recommended naming scheme — and bring existing files in line.** File names
  and folder names are offered separately, because their consequences differ: a new file
  name is harmless, a new folder name can cost the watched state in your media server.
  Folder names apply only to titles arriving from now on, and it says so.

  One tickbox goes further and renames **files that are already on disk**. That run
  survives a restart and picks up where it stopped — proven on 3531 files — and shows its
  progress to anyone who opens the page, not only to the browser that started it. It
  refuses to start while old format names would flow into the file names, because that is
  not a blemish but a second full run to undo.

- **Radarr and Sonarr can tell your media server.** After an import or a rename, Plex,
  Jellyfin or Emby learn about it instead of waiting for their own next scan.

  With a **preview of how paths get rewritten**. Radarr names a path from its own point of
  view; if the media server knows a different one, the call arrives, is acknowledged, and
  nothing happens — for years, without an error appearing anywhere. Nexview compares both
  sides and shows the rewriting before you agree to it. Where it cannot work the mapping
  out, it says so and refuses rather than guessing. Existing links are re-checked too,
  because they can stop working in silence.

- **Ask for single episodes.** On a series page you can now pick a season or individual
  episodes instead of the whole show, counted the way Sonarr counts them rather than the
  way we would. Cancelling removes **only what you ordered** — the series stays for
  everybody else who wanted it.

- **Parents can portion a child's wish.** One season, or two episodes to try. A partial
  release no longer closes the other children's wishes, and once a released wish is done
  while the series is not, the child gets an *I want more of this* button instead of a dead
  end.

- **Radarr and Sonarr call you, instead of being asked.** Nexview enters itself as a
  webhook in both — after proving the connection first, and without touching entries
  somebody else made. When the call comes in, the sync round is pulled forward instead of
  waiting for the next tick.

- **Every instance is its own tile.** Its own name, its own Save, its own logo. And with it
  a change worth reading twice: **who picks profile and folder is now decided per
  instance** instead of per service. A rule never set follows the default instance, so an
  existing installation behaves exactly as it did before the update — but a 4K instance can
  now be strict while the standard one stays open, or the other way round.

- **Remove an instance cleanly.** What it means is spelled out before you click, and the
  webhook entry over in Radarr is swept along. Handing storage back keeps working
  afterwards, even though the instance is gone.

- **"Downloading" while it downloads.** The queue is asked, and the word on the title
  changes with it.

- **What the instance complains about reaches you.** Radarr's own health warnings used to
  end up in the log where nobody looked. Upgrade notifications also hurry up now when the
  file on disk is growing.

### Changed

- **The settings open on *System*.** The first tab in the row is now also the tab you land
  on; before, opening settings highlighted an entry nobody had clicked.

- **Quality profiles sit next to Radarr and Sonarr**, before *Media server*, because that
  is what they are about.

- **Deleting a quality profile asks in a Nexview window**, not a browser popup. The browser
  dialog looks like a warning from the browser, ignores every bit of styling, and — the
  point — cannot show **where** the profile currently lies. The new one names the
  instances, and says plainly that nothing happens in Radarr. A test now forbids
  `confirm`, `alert` and `prompt` across the whole interface, because a comment saying
  "those were the last two places" had already failed to stop the next one.

- **The TRaSH Guides are credited** under *Credits* and in the README. Nexview ships a
  snapshot of their data and fetches newer versions on request; the scoring is their work,
  under MIT.

### Fixed

- **A failed request cost twice.** The title showed *Failed* to everyone with no way to ask
  again — the server would have accepted it, only the button was gone — and the attempt
  still counted against the piece quota. Failed now behaves like every other finished
  state.

- **Cancelling could trap a request forever.** Sonarr answers 500, not 404, when the series
  was already removed by hand, and every retry hit the same wall while the dialog swallowed
  the error. Cancel now checks whether the title is still there, and the dialog says what
  went wrong instead of silently staying open.

- **Error messages appear in your language.** Stored failures carry a code, so the
  interface builds the sentence in the configured language instead of always German.

- **"Watched, when is unknown" instead of "never".** Two different things that looked the
  same.

- **4K-only setups were overlooked** when the instances were listed.

- **A series could fail for a whole day** on a stale cache when TMDB did not have the TVDB
  id yet. TMDB is now asked again before giving up.

- **The progress display could topple the whole sync round.**

- **The description now says where the age limit actually lives.**

- **Everything Nexview says outwards is English**, enforced by a test rather than by
  discipline.

---

## 0.22.0 – 26.08.2026

### New

- **Backups you can actually take with you.** Settings has a new entry under *System*:
  *Backups*. Nexview already wrote a copy before every schema change, but that copy sat in
  the same directory as the database — lose the volume and it went with it. Now you can
  make one on demand, give it a note, and **download it**.

  What you get is an **encrypted ZIP** holding the database, the profile pictures and the
  key file `secret.key`. The key has to come along: the credentials for Radarr, Sonarr,
  TMDB and the mail server are encrypted with it, and without it they cannot be read again.
  That is also why the archive needs a password — and why it is a plain AES ZIP rather than
  a format of our own. You can open it with 7-Zip or your file manager; you do not depend
  on Nexview to get at your own data.

  **Caches are left out**, and that is the difference between 180 MB and 3: on a grown
  library over 90 % of the database is cached TMDB responses, and those come back on their
  own within hours.

- **Back up on a schedule.** Daily, weekly or monthly — weekly by default. Until now an
  automatic backup only happened when the schema changed, which in practice meant only on
  update. Between two versions that can be months; whoever deleted something by accident on
  a Tuesday had no copy from Monday. How many automatic copies to keep is now yours to set
  as well. Ones you made by hand are never cleaned up.

- **Restore from a backup — in the setup wizard and later.** A fresh installation now
  starts with a question: *start fresh* or *restore from a backup*. And a running
  installation can be rolled back too, from the same page the backups live on.

  Nexview looks at the archive first and shows you what is in it — which version, from
  when, with which note — before anything is replaced. A backup from a **newer** version is
  refused: Nexview can carry data forward but never back, and restoring one would damage
  the installation.

  **Afterwards nobody is signed in any more**, on purpose. And a warning that is worth
  reading: only Nexview is rolled back. Whatever happened in Radarr, Sonarr or on the media
  server in the meantime stays as it is.

- **Deleting an account no longer cancels approved orders behind your back.** When an
  account is dissolved, Nexview already asks what should happen to its finished items and
  its half-downloaded seasons. Approved orders that had not produced a single file yet were
  the exception: those were cancelled and taken out of Radarr without asking.

  The reasoning — *nothing has downloaded, so nothing is lost* — holds for disk space but
  not for intent. Somebody wanted the title, somebody approved it, it is on its way; the
  requester leaving does not make it less wanted by the household. Now it is the third
  question in the same dialog. Unticked by default: a kept order keeps downloading, and
  that is the operator's disk.

- **API tokens, so something other than a browser can talk to Nexview.** In your profile
  under *Account → Security*: create one, name it, revoke it. It is sent as
  `Authorization: Bearer …`, and the plain text is shown exactly once — afterwards only a
  checksum remains, and not even an administrator can look it up.

  **A token has exactly the rights of the account it belongs to.** That is the whole design,
  and it is deliberately unlike Seerr: there, a single global key is tied to the owner
  account, so anything done through it is auto-approved even when you wanted a limited
  service account — an open complaint there for years. Here, role, quota, approval and
  blocklist apply to a token exactly as they apply to its owner, so there is no second set
  of permissions to maintain. Need a service account with few rights? Create a *user* with
  those rights and give it a token.

  One switch on top: **may only read**. It covers the case that actually comes up —
  dashboards and monitoring — and it is enforced on the HTTP method, which is only sound
  because not one of the 89 GET paths changes anything. That was measured, not assumed.

  Child accounts get none, expired tokens stop working, and every log line says *which*
  token acted, not just who owns it.

- **Administrators can see who holds a token.** Settings, under *System → API tokens*: every
  token in the installation with its owner, when it was made and when it was last used. That
  last column is the useful one — a token nobody has touched in months is visibly dead.

  **You can look, not revoke.** Only the owner can switch off their own token. This is a
  decision, not an omission: there is no protected operator account yet, so an appointed
  administrator could otherwise shut off the tokens of the person who actually runs the
  server. The blunt instrument that does exist today is deactivating the whole account,
  which locks its tokens along with it — all of them, and the person too.

- **A promised interface: `/api/v1`.** Nexview has around 190 addresses, and nearly all of
  them are an inside part of the application - the interface talks to the backend and both
  change together. That is fine, and it should stay that way: this very release renamed a
  field from `storniert` to `offen` because the new name fits better.

  For anyone building against it from outside, that is useless. So thirteen endpoints now
  also live under `/api/v1`, and **for those there is a promise**: as long as `v1` is in the
  address, nothing disappears from these answers. Should something have to break, `/api/v2`
  appears beside it and v1 keeps running.

  What is in: searching, title details, making and tracking your own requests, your quota,
  what was recently downloaded, three counters for dashboards, health and version. What is
  deliberately out: the whole administration - promising that would freeze the very
  configuration model that keeps being worked on. It all stays reachable under `/api/…`,
  just without a promise.

  The handlers are the same ones, registered a second time, so behaviour cannot drift. Two
  tests guard it: one that the surface is exactly those thirteen, and one that holds the
  shape of their answers and complains when a field goes missing.

- **Sign out everywhere.** In your profile, next to the password. Ends every sign-in of this
  account on all other devices while keeping you signed in here.

  This closes a gap that 0.21.0 named openly but did not fix: signing out only takes the
  cookie out of *this* browser. Anyone who copied it beforehand kept getting in until it
  expired — up to 30 days — and the only remedy was to change your password. So you had to
  change a password that was never the problem.

### Changed

- **The settings look the same on every page now.** The bar had grown to ten entries and
  wrapped on narrow screens; *Address*, *Mail*, *Log* and *Backups* moved together under a
  new **System** entry, which sits first. Every tab now carries an icon.

  The real cause of the unevenness was not sloppiness on single pages: there were three
  different implementations of a sub-navigation row, and the component that draws a
  highlighted settings block existed only inside the services page. Both now live in one
  place, so the pages cannot drift apart again.

- **Two browser dialogs are gone.** Deleting a notification target asked through the
  browser's own popup — the one Chrome puts *"localhost says"* above. Both are proper
  dialogs now, like everywhere else in Nexview.

- **Your profile got a sub-menu.** *Account* had grown into six blocks stacked on one page —
  picture, name, email, language, password, and at the very bottom the new API tokens. The
  most useful new thing sat furthest down, behind everything you rarely touch.

  It is now split by the reason you came: **Profile** (who am I — picture, name, email,
  light or dark), **Security** (who gets into this account — password, signed-in devices,
  API tokens, deleting the account) and **Language** (language and region). Old links like
  `?reiter=sicherheit` still land where they should. The profile's tab row also uses the
  same component as the settings pages now, icons and all.

### Fixed

- **`/docs` was a blank white page — in every installation.** The browsable API documentation
  loads Swagger UI, and FastAPI fetches it from a CDN. Version 0.21.0 added a
  Content-Security-Policy that allows scripts only from Nexview itself, so the browser
  refused both the stylesheet and the script and rendered nothing at all. Not broken-looking:
  empty. `/redoc` was dead for the same reason.

  This slipped through because the policy was tested against the *application*, which kept
  working. The documentation pages do not belong to the application — they belong to FastAPI,
  and nobody opens them in day-to-day use.

  Swagger UI now ships **inside the image** (1.7 MB) and is served from Nexview itself. The
  policy stays as strict as it was, and the documentation works on a machine with no internet
  at all — which for something that runs on a NAS in a basement is not an edge case. `/redoc`
  redirects to `/docs`; keeping a second view of the same data would have cost another
  megabyte.

  `/openapi.json` was never affected — it is plain JSON and needs no scripts.

- **The thirteen promised endpoints now describe themselves in English.** Every docstring in
  Nexview is German, because that is the language the project is written in, and FastAPI puts
  those same docstrings on the public documentation page. The `/api/v1` routes now carry an
  explicit English description that takes precedence, while the German reasoning stays in the
  code where it belongs. The remaining 151 descriptions are still German — none of them is
  promised to anyone.

- **A brand-new installation wrote a backup of an empty database.** On the very first start
  the schema check reports that everything is missing, and Nexview dutifully made a copy
  that protected nothing while using up one of the five slots.

---

## 0.21.0 – 26.08.2026

### New

- **Nexview shows you what is lying around unused.** Statistics has a new entry: *What is
  lying around unused*. It lists titles nobody has watched in a while — biggest first — with
  how much room they take, when they were last watched, by whom, and who they are attributed
  to. Filter by movies or series, search by title, and set the period from a few months up
  to several years.

  **Two clocks, not one.** A title only shows up if nobody watched it within the chosen
  period *and* it has been here at least that long. With only the first clock the list would
  effectively be sorted by size, and the 60 GB file that arrived yesterday would sit at the
  top of it.

  Everyone finds the same list for their own titles under *Profile → Storage*, and can hand
  something back from there.

- **Deleting has a grace period.** Marking something for deletion does not delete it — it
  sets a date fourteen days out. Until then it stays, marked, and one click takes the mark
  away again. Anyone who watches the title in the meantime cancels the deletion on their
  own, without ever learning there was one.

- **A monthly mail, if you want it.** Once a month Nexview can send you what is lying
  around: at most thirty lines, biggest first, with a link straight into the list. Off by
  default, and the switch is in your profile. Nothing goes out without a mail server and a
  public address — a mail with a button that leads nowhere is worse than no mail.

- **Requests that were put aside come back.** A request that was deferred stayed deferred,
  and nothing brought it back. It now reappears under open approvals as soon as it fits
  again.

- **Series tiles say which seasons are here.** A tile for a series looked the same whether
  one season had arrived or all of them.

### Changed

- **Staying signed in no longer relies on the browser's storage.** The proof that you are
  signed in used to sit in `localStorage`, where any script on the page could read it. It
  now lives in a cookie that JavaScript cannot read at all, that only travels to the
  sign-in routes, and that does not go along from other sites.

  **Changing your password now really does end every other session.** The docstring had
  been claiming that for a long time; it was not true.

  ⚠️ What this does *not* cover: signing out still only takes the cookie out of *this*
  browser. Anyone who copied it beforehand can keep coming back until it expires. That was
  no different before — but it is worth saying plainly.

- **The browser now refuses foreign scripts.** Nexview sends a Content-Security-Policy: the
  browser runs only code that came from Nexview itself, and loads images only from the
  handful of hosts the covers come from. Should anything ever manage to get a script onto
  the page, the browser turns it away before it runs.

### Fixed

- **Ratings on a movie page returned an error since 0.19.0.** Every single call to the
  ratings of a movie failed — in 0.19.0 and in 0.20.0. A rewrite left one caller behind,
  and nothing noticed. A test now walks the whole codebase for calls into functions that no
  longer exist.

- **Two switches in the profile did nothing.** Two of the mail switches were saved nowhere;
  turning them on or off changed nothing at all. The list of switches is now derived from
  the schema itself, so the next one cannot be forgotten the same way.

- **Storage was counted twice for the same file.** A file that Radarr and the media server
  both report — under different quality labels — was booked twice over. On a grown library
  that adds up to hundreds of gigabytes that were never there.

- **Bold text showed its asterisks.** In several places text came out as `**like this**`,
  most visibly in the *Everything that's new* window.

### Under the hood

- **The interface has tests now.** 37 of them run without a browser in seconds, and one
  runs in a real Chromium against a real server: sign in, reload, still in, sign out, out.
  That last one is the only way to prove that the browser really keeps a sign-in across a
  reload — the session lives in a cookie no script can read, so nothing short of a real
  browser can tell you. All of them run in CI on every push.

---

## 0.20.0 – 25.08.2026

### New

- **Signing in now has a brake.** Until now a machine could try passwords as fast as the
  connection allowed — there was no rate limit and no lock, anywhere. After three wrong
  attempts the next one has to wait a second, then two, then four; after ten the door
  stays shut for fifteen minutes.

  **The lock opens again by itself.** A lock that needs an administrator to open it
  locks out the administrator, sooner or later. And an attempt that is turned away does
  not extend the wait — otherwise anyone could keep a housemate locked out for good just
  by keeping at it.

  Three doors are covered, not one. Besides signing in to Nexview there is signing in
  with a **media-server password**, and that one is the worse of the two: Nexview hands
  the password to Plex, Jellyfin or Emby, and it needs no Nexview account at all. Without
  a brake, Nexview was a comfortable way to guess passwords against your media server,
  with somebody else's return address on it. The links sent by mail are covered too.

  **Nobody who knows their password is affected.** A wrong password counts; a deactivated
  account or an unconfirmed address does not — those are people who know their password
  and are waiting for something else. And a correct password clears the counter, even
  when the sign-in then fails for one of those reasons.

- **Nexview can be told where the caller's address comes from.** Counting always happens
  per account, and that needs no configuration. Counting per address is extra, and it
  needs `NEXVIEW_CLIENT_IP` — `direct`, `proxy` or `proxy:2`.

  Left unset, addresses are not used at all, and that is deliberate. Nexview cannot tell
  on its own whether a reverse proxy sits in front of it, and behind one **every** request
  looks like it comes from the same address. Guessing wrong would mean the first typo
  locks out the whole household, the administrator included. So Nexview does not guess.

- **Error messages now come in the language you picked.** The interface has always been
  bilingual, but the messages from the server never were: switch Nexview to English, mistype
  your password, and up came „Benutzername oder Passwort ist falsch." All 76 of them speak
  both languages now.

  The reason it stayed hidden for so long is that you have to make a mistake to see one.
  And the reason it happened at all is that the interface texts live in the frontend, which
  was bilingual from the first day, while the error texts live in the backend, which had no
  way of translating anything.

  **The server does not translate — it names.** It cannot know which language you picked:
  that choice lives in your browser, and on the sign-in page there is not even an account
  it could hang a language on. A server translating there would have to guess, and would
  guess wrong for exactly the person who switched on purpose. So it sends a name for the
  problem, and the interface writes the sentence. A test walks the whole source and fails
  if any name is missing its text in either language — forgetting one is no longer possible.

  Two kinds of message stay as they are, on purpose: what Plex, Jellyfin or Emby report
  back arrives in *their* language, and translating that would mean inventing it.

- **The port inside the container can be moved.** Nexview could not be installed on host
  networking if something already held port 8000. It listened on a fixed 8000, which stays
  invisible in the normal case because the port mapping hides it. With host networking
  there is no mapping: the port inside the container *is* the port on the server, and there
  was no way around the collision. `NEXVIEW_PORT` now moves it. Left unset, everything
  behaves exactly as before.

  Reported by the TrueNAS catalogue maintainer while Nexview was being taken into their
  catalogue; it applies just as much to Unraid and plain Docker.

### Fixed

- **Error replies were losing their headers.** Whenever a built frontend sat next to the
  backend — which is to say, in every container — one handler caught *every* error and
  rebuilt the reply, quietly dropping whatever headers the endpoint had attached. Nothing
  looked wrong: the status was right, the message was right, only half the reply was
  missing. It cost every "not signed in" reply its `WWW-Authenticate` header, and it would
  have swallowed the new brake's `Retry-After` as well, so the sign-in page could never
  have said how long to wait.

---

## 0.19.0 – 25.08.2026

### New

- **"Tell me when it lands" — waiting for a title without requesting it.** If
  someone else had already requested a title, it could not be requested again —
  and after that the second person never heard another thing about it. They were
  not even told when the title arrived, which was the one thing they wanted to
  know.

  For a **film** the button sits where the status line normally is ("searching"),
  so it appears exactly when there is something to wait for. You are told once,
  and the reminder is then done.

  For a **series** it sits permanently next to the request button and covers the
  whole series. The reason is technical: the state "requested, nothing left to
  do" practically never occurs for a series while any season is incomplete — a
  button tied to a condition that never happens is not an offer. Every new
  episode is reported, because that is usually what you are waiting for.

  **Always bundled.** When a season pack of eight episodes comes down, that is
  *one* message about eight episodes, and consecutive numbers are pulled
  together: "S2: 1-3, 7" instead of four separate notes. Eight messages in the
  same minute would be the fastest way to make somebody switch notifications off.

  The first time a season is seen, the current state is only recorded, not
  reported — otherwise the reminder would immediately be followed by a message
  about twenty episodes that had been there all along.

- **Nexview tells you what your own subscriptions already carry.** Put your
  streaming services in your profile, and when you request something you get the
  one sentence that can change your mind: "Already on your Netflix." It is a
  **hint**, not a block — nothing is prevented, and the request button keeps its
  label.

  For series a different sentence appears, and there is a reason: the source says
  "on Netflix" about the *series*, not about the fourth season that is missing
  there — and that is exactly the case in which somebody requests it. The hint
  says so plainly instead of claiming something it does not know.

  The same comparison appears where the decision is made: in the approvals list
  ("Mira could already watch this on Netflix") and for parents deciding on a
  child's wish. It is measured against the subscriptions **of the person asking**,
  not those of the person deciding — the decider may have no Netflix, but the
  question is whether the requester could do without the download. In the
  approvals list the hint only shows on requests that are genuinely waiting for a
  decision: with automatic approval the request was never on the decider's desk,
  and the hint would be a reproach with no one to receive it.

  The data costs nothing. TMDB passes it through from JustWatch and attaches it to
  every detail query anyway. The list of services is hand-picked: TMDB lists 194
  providers for Germany and 292 for the United States, with storefronts, niche
  channels and sub-tenants such as "Paramount+ Amazon Channel" ranked alongside
  Netflix. Their own ordering does not help — it puts the Apple TV Store and
  Google Play Movies **above** Disney+.

- **The region picker now knows 139 countries instead of eight.** It comes from
  TMDB rather than from the source code: anyone in the Netherlands, Poland or
  Canada simply could not state their country. The countries offered are those
  with provider data — offering a country that later has nothing to say would be
  a promise without cover.

- **A note for everyone who never picked a region.** The setup wizard does not ask,
  and the field starts empty, so most people quietly inherit the operator's
  default. For cinema dates that is an inaccuracy; for "already on your Netflix"
  it is a false claim about a person, because the catalogue of Netflix
  Switzerland is not the German one. A yellow strip says so, disappears by itself
  once a region is set, and can be dismissed for the current session.

- **Emby, as a third media server next to Plex and Jellyfin.** Connecting, signing
  in, matching the library and the watched state per person — all as before, just
  with one more server. Running them side by side, as introduced in 0.18, is
  unchanged: connect all three if you like, and the watched state is merged across
  them.

  Measured against a real server (Emby 4.9.5.0): Emby and Jellyfin speak the same
  language. The same endpoints, the same fields, even the same identification
  header — all five sign-in variants that were tested answered. The Emby adapter is
  therefore derived from the Jellyfin one rather than being a second copy: two
  nearly identical files side by side would mean every fix has to be made twice —
  and the second time it gets forgotten.

  **Emby accounts have no e-mail address either.** So the same rule as for Jellyfin
  applies: signing in with Emby does not create an account, it is linked from your
  profile. Without an address there is nothing for Nexview to recognise somebody
  by, and an invitation would quietly end in a second account with no password.

  The PIN that Emby optionally keeps per account is no obstacle: it belongs to the
  display settings, not to permissions — a profile PIN for switching on a shared
  device, the kind you know from Netflix. Signing in with username and password is
  unaffected. Measured against an account that has one set.

- **The history of a request.** "Why is this taking so long?" is the most common
  question, and Nexview always knew the full answer — requested when, approved by
  whom, searching since when, last checked when. All of it showed as a single
  status word. A button in "My requests" now opens a timeline: finished steps green
  with a tick, the running one amber, the coming ones grey. A path that was broken
  off ends where it ends — under a rejection there is no grey "done" step that
  would be a promise nobody is going to keep. Two facts reach the requester for the
  first time: who approved it (or that it went through automatically) and when the
  title was last looked for.

- **Ratings go stale when Radarr fetches a better file.** Radarr and Sonarr keep
  going until the quality profile is met. A rating, though, was about the file that
  was there at the time — after that a "this was bad" sits on something that no
  longer exists in that form. For the operator that is the worst kind of feedback:
  about a state they can no longer check.

  When the file grows noticeably, the rating is marked as stale. It **stays** —
  deleting it would lose the information, and empty stars with no explanation would
  look like a fault. It no longer counts in the statistics, because that page
  answers "how happy are people with what is here". The person affected gets a
  message and can rate again.

  This is spotted during the status check that runs anyway — the size is in the same
  reply that answers "is the title still there?". Deliberately **not** in the storage
  measurement: that can be switched off, and a rating goes stale even where nobody
  keeps quotas. It does not apply to season requests — the size on a series entry is
  that of the whole series and also grows when a different season is upgraded.

- **Anyone can rate, not just the person who ordered.** Feedback on quality hung off
  the request. Everything else followed from that: only whoever had ordered saw the
  stars — and someone who watched the same film two weeks later and noticed the
  audio track was missing had no way to say so.

  This is not about taste — that is what the heart is for — but about the **file**,
  and anyone who has seen it can judge it just as well. So the rating now hangs off
  the title. The stars are on every detail page of a title you have; in "My requests"
  they stay as a shortcut, because the moment right after "already downloaded" is
  when somebody rates.

  Deliberately **no** gate on the watched state, although Nexview knows it: it says
  that somebody watched the *title*, not *this file*. After an upgrade by Radarr the
  tick stays, even though it meant the old version — so it is no proof. Instead
  validity hangs off the file itself.

  **Series are judged per season.** The files sit per season, the quality differs per
  season. Rating a series as a whole would mean passing judgement on ten different
  files at once.

  Existing ratings move across on first start. Administrators still do not rate —
  they answer everybody else's feedback.

- **The feedback view now shows every rating.** It showed requests that happened to
  have a rating — a leftover of the old link. Since anyone with a title in front of
  them may rate, that was a view with holes: precisely the judgements of people who
  never ordered anything were missing. On a real database that was two out of seven.
  For the operator it makes no difference whether there is a request behind a piece
  of feedback.

- **A weak rating can become a ticket.** Somebody giving one or two stars is usually
  describing a problem — and a problem disappears into an average, whereas a ticket
  has a state and stays open until somebody has dealt with it. The dialog offers it,
  since the text is written anyway. It is not offered when an open ticket from the
  same person already exists for that title: the operator would otherwise get the
  same thing on their desk twice, and the user would think their first one had been
  lost.

### Changed

- **Quotas: item count and storage now apply together.** Until now this was a
  house-wide either-or — a switch decided whether the number of requests counted or
  the space used. The switch is gone. The tab is simply called **Quotas** and holds
  three defaults: films, series, storage. A request goes through when **both** limits
  have room left; the message says which one stopped it. To limit by only one of
  them, set the other to "unlimited" — that is one setting fewer than a mode.

  Every limit now has **three states** on an account: *default* (the house value),
  *unlimited* (explicitly no limit) and a number of its own, where **0** means "may
  request nothing". Before, "unlimited" was an empty field — once you had entered a
  number, there was no way back.

  ⚠️ **The 0 for storage has changed meaning.** It used to mean "unlimited for this
  account" and now means the opposite. Stored zeros move to "unlimited" automatically
  on first start; without that, an account would have been quietly locked overnight.

  ⚠️ **If the switch was on "count", all holdings move into the house once.** The GB
  limits had no effect in that mode, but the accounting kept running in the
  background. Without this step people would have been abruptly blocked after the
  update — because of a number that had been sitting around for months, and a history
  they knew nothing about. No file is touched, entered limits stay and take effect
  from now on.

- **The period for the item count applies house-wide.** It used to sit on each account
  separately. But three accounts with three different periods no longer explain to
  anyone what "3 films" means. Existing settings move across: where an account
  deviated from the week, the most common value wins.

- **The storage tab, house holdings and "I don't need this any more" are now there for
  everyone.** They hung off the old main switch and were therefore invisible to anyone
  limiting by item count. Measuring always happens, limiting only on request — so the
  chain "hand it back → the operator decides → house, keep or delete" is now open to
  every household. For operators that means: there can now be a handover on your desk
  that never used to come.

- **Resetting is a button instead of a side effect.** Switching the mode used to set
  the accounts quietly to zero. Now there is "move all holdings into the house" in the
  quotas and "reset storage" on each account — both with a confirmation and with
  numbers. The second is also the way out of the case below.

- **Titles that Radarr or Sonarr no longer carry are now recognisable.** Removing a
  title there while keeping the file creates an entry that still counts but can no
  longer be deleted — Nexview only ever deletes through those services. Such rows now
  carry a marker with an explanation. Until now only the operator noticed, and only
  when trying to delete.

- **"Language & region" and "Security" have moved into "Account".** Eight tabs became
  six, and the account page uses the full width in two columns. Instead of five save
  buttons underneath each other there is **one** for the whole page; profile picture,
  password and account deletion keep their own, because those are actions rather than
  settings. Changing the password opens a dialog instead of leaving three permanently
  empty fields in the column. The old addresses `?reiter=sprache` and
  `?reiter=sicherheit` still work.

### Fixed

- **Deferred requests were a dead end.** "Yes in principle, just not now" promises that
  it will be approved later and that nobody has to ask again. The part after the comma
  was never built: approving and rejecting explicitly required "waiting for approval",
  and a deferred request is not. The decider got "no longer waiting for approval", and
  the requester on a second attempt got "already deferred, it can be approved once you
  have room again" — both messages pointed at a path that did not exist. Now both
  decisions accept deferred requests, and the buttons appear on them too. Deliberately
  one at a time only: bulk approval stays with the waiting ones, otherwise "approve
  all" would sweep a single decision back up.

- **The watched-state sync would have crashed for Plex users.** When the account number
  was passed through, Jellyfin and Emby were adjusted and Plex was not — the caller
  handed over two values, the adapter took one. Caught by a test, not in the field.

- **Library entries from the media server carried no release year.** The field list did
  not ask for it, so it did not come, and every entry sat there with `year=None`. That
  sounds like trimming and is not: the title fallback in the library match compares
  title **and** year, so that "The Lion King" from 1994 is not the same as the 2019
  remake. Without a year it does not work at all — titles without a TMDB or TVDB id
  therefore counted as absent. Found while measuring against Emby; it affects Jellyfin
  just as much.

- **The tab for the region was named after a page that no longer exists.** "Default for
  Discover", with the note "you can change it in Discover at any time" — except Discover
  has been out of the menu since 0.17, and the region filter there was removed with it.
  That made the tab the only place where the region could be set at all, and it pointed
  at a path that was gone.

---

## 0.18.0 – 24.08.2026

### New

- **Nexview is now under the AGPL instead of the MIT licence.** The source stays
  public and free, and running Nexview unchanged asks nothing of you. What changes is
  what happens if somebody builds on it: anyone who modifies Nexview and lets others
  use their version — including as a hosted service, where no files ever change hands —
  now has to make their changed source available too. Versions up to 0.17.0 remain
  under MIT; that permission was given for good and is not being taken back.

- **Jellyfin, alongside Plex rather than instead of it.** Both servers can be
  connected at the same time, and each person may link an account on each. The
  watched state is merged across them: a title stays marked as seen while *any*
  connected server still reports it, so adding a second server no longer wipes
  the ticks the first one gave you. Where two servers disagree, Nexview can now
  say so instead of picking one.

  Signing in works with Jellyfin too — but it will not create an account.
  Jellyfin gives no email address for an account, and the address is the only
  thing that lets Nexview recognise somebody who already has an account. Without
  it, a person with an invitation would quietly end up with a *second* account,
  with no password and no way back in. Those who have an account link Jellyfin
  from their profile instead; the sign-in form says so before anyone falls into
  it.

- **The sign-in page shows the ways that exist.** Instead of a fixed "Sign in
  with Plex" button it now says "Sign in with" and offers one logo per connected
  server. An installation running only Jellyfin used to get a Plex button that
  failed on click — the flow behind it is built around plex.tv, which Jellyfin
  has no equivalent for.

- **Media server accounts have their own place in the profile.** They used to
  sit at the bottom of "Security", below the password form, where nobody
  looking to connect Plex would think to search.

- **The disconnect button now says who it would shut out.** Disconnecting the
  media server used to happen on a single click, without a word. For accounts
  that only ever came in through that server — no password of their own — this
  closed their only door. A confirmation now counts them by name beforehand,
  and the server refuses outright unless the administrator explicitly overrides
  it. The same check already guarded people disconnecting *themselves*; it was
  missing one level up. The dialog also appears when nobody is at risk and says
  so — a warning that only ever shows up in an emergency is not read the first
  time it matters.

- **The user list shows who is linked, and who has no password.** Both facts
  were already known to the app and shown nowhere. The link is quiet, in the
  grey summary line; the missing password gets a badge, because it is the one
  thing that turns a disconnect into a lockout.

- **The log finally contains the crashes.** An unhandled server error was
  written by uvicorn to a logger that never reached Nexview's own log file. An
  administrator downloaded the log and precisely the crash was missing from it —
  it only existed in the container output. Every unhandled error now lands in
  the file with its full stack trace, and so do uvicorn's own start-up and
  shutdown errors.

- **A number for every request.** Each incoming request gets a short number
  that appears in every log line it produces. When something breaks, the error
  message shows that number: the user passes on six characters, the
  administrator types them into the log search and sees the complete course of
  that one click — instead of guessing at timestamps. Clicking a number in the
  log view filters to that request.

- **Four recording levels, switchable while running.** *Quiet*, *Normal*,
  *Detailed* and *Everything*, changeable under Settings → Log without a
  restart. The two deep levels switch themselves back off after 30 minutes, 2
  hours or 8 hours — a forgotten diagnostic level would otherwise overwrite the
  very lines it was turned on to capture. `NEXVIEW_LOG_LEVEL` overrides the
  setting for the case where Nexview does not start at all.

- **Every call to the outside is now visible.** TMDB, Radarr, Sonarr and the
  media server wrote nothing of their own; whether a failure showed up depended
  on which caller happened to catch it. Each call now produces one line with
  method, host, path, status and duration — as a warning when the other side
  rejects the key or fails, as a detail line when it worked. API keys are
  masked out of the addresses.

- **Log messages are English throughout.** About sixty messages were German,
  which made the log unsearchable — looking for "not reachable" missed half the
  cases. A test now keeps the rule: a German log message fails the build. The
  user-facing texts stay translated as before.

### Fixed

- **A second media server no longer displaces the first.** Every account held
  exactly one media server identity, in a handful of columns. Connecting
  Jellyfin while linked to Plex overwrote that link — name, address and the
  personal token, without a word. Identities now live in a table of their own,
  one row per provider, each with its own token. The columns remain as the most
  recently linked one, and exactly one function writes them.

- **Each server keeps its own access.** Jellyfin issues tokens per *device*,
  and Nexview announced itself under a single device name for everything. Signing
  in personally therefore revoked the administrator's server connection, and two
  people signing in revoked each other. Every purpose now has its own device
  identity.

- **The library count on a server's page was not that server's.** It counted
  distinct titles across all connected servers and showed the same number on
  every page — and before that it counted rows, so the same film indexed by two
  servers was two titles. The page now shows only when it last synced, and the
  button syncs only the server whose page it is.

- **One unreadable notification no longer silences the whole bell.** A
  notification whose type had been renamed away could not be unpacked, and the
  error took the entire list with it — the bell showed "nothing new" while the
  counter beside it kept claiming unread messages. Measured in a real database:
  four such rows had been hiding a genuine, unread piece of feedback for a
  week. Rows of a vanished type are now cleared away at start-up, with a
  warning naming them, and the same applies to the outgoing channel queue.

- **The comment above passwordless accounts was lying.** It claimed such an
  account could set a password later in its profile. It cannot — that route
  demands the current password, which the account never had. The two routes
  that do work are written down there now.

- **The level filter no longer hides errors.** Choosing "WARNING" in the log
  view compared for equality and therefore left out the ERROR lines — exactly
  the ones being looked for. A level now means "this level and above".

- **The watchlist hint pointed at the wrong tab.** It told people to link their
  Plex account under "Security" — which is where media server accounts used to
  live, until this release moved them into a tab of their own. It now names the
  place they are actually in.

- **Downloading the log includes the rotated files.** During a hunt the
  interesting section has often already rolled over into the previous file.

---

## 0.17.0 – 23.08.2026

### New

- **Browse: the whole catalogue, not just the last few weeks.** Discover only
  ever knew a rolling window of at most a year, so everything older was
  reachable by free-text search alone. The new *Browse* area opens the back
  catalogue in shelves — *Hidden gems*, *Timeless classics*, *Under 90
  minutes*, five decades and every genre. Every shelf works on an empty
  library and without any personal data.

- **"What to watch?" — a few questions instead of a search.** The first menu
  entry opens a guided pick: who is watching, what are you in the mood for,
  does it have to play tonight, how much time is there, something new or
  something familiar. Six questions at most, and the tree adapts — answering
  "only what's already here" drops the "hidden gem?" question, because in your
  own library it has no meaning. It ends in twelve suggestions with a re-roll.

- **"With children" sets an age rating, not a genre.** It means demonstrably
  "FSK 6 at most", using the same translation the child accounts use. No mood
  is taken away for it: with that limit, horror still returns *The House with
  a Clock in Its Walls* and *The Witches* — children like a scare, they need a
  limit, not a nanny.

- **Filtering by six human questions instead of thirteen controls.** How much
  time, what are you after (genres, includable *and* excludable), which era
  (real decades), how well known, does it have to be here already, and the
  order. What is gone was never a question anyone asks: original language,
  region, "released in DE only", "hide unrated", "hide without description",
  "feature films only", "known titles only" — all of them workarounds for
  noisy data, and all of them now silently the default.

- **What you set lives in the address.** A filtered result can be sent to
  someone or bookmarked. The old Discover page forgot every setting the moment
  you left it.

- **Personal shelves, on top and never as a gatekeeper.** *Not seen in a
  while* uses your watch history; *Because you like X* gives every favourite
  its own row instead of blending them into one. At most three of those, one
  slot always held by the newest favourite and the others rotating daily, so
  a hundred favourites do not mean a hundred shelves — and none of them stays
  invisible forever.

- **A list view** on every Browse page, showing runtime, age rating and two
  lines of plot side by side.

### Changed

- **"Discover movies" and "Discover series" have left the menu.** After the
  rebuild, Browse answered every one of their questions better except one —
  "what came out recently?" — and that is now the *Newly released* shelf. The
  addresses `/filme` and `/serien` still work, so old bookmarks do not break.
  The menu is now *What to watch? · Browse · People · Calendar · Search*.

- **The calendar asks both noise questions at once.** "Big studios" and "known
  titles" were offered as alternatives, but measured against a real week
  neither contains the other: the studio list catches brand-new streaming
  series that have no votes yet, the vote floor catches good titles without a
  big distributor. Choosing one always lost the other half. *Sensible
  selection* now asks both — 18 real entries for that week instead of 12 or
  15, with 68 noise entries still filtered out.

- **The calendar separates films from episodes** instead of "everything /
  already requested". Your own titles already sit in their own group at the
  top of each day, so that switch only hid what came below it. "Which episodes
  air this week?" and "which films are released?" are two different questions.

- **The filter labels are questions.** "Selection / Release / Scope" became
  "Show what? / Which date? / How strict?" — three abstract nouns told nobody
  what the control does.

### Fixed

- **"Highest rated" returned noise.** TMDB has no weighted ranking, and the
  floor was five votes: a film with twenty votes and a 9.4 average outranked
  *The Godfather*. The floor is 300 now. This also repairs the sort on the old
  Discover page.

- **A runtime limit was not kept.** TMDB's own `with_runtime` filter is
  unreliable — asking for at most 95 minutes returned a 97-minute and a
  99-minute film. The runtime is checked again on the server, where the real
  value has been fetched anyway.

- **Films between 126 and 129 minutes were unfindable by runtime.** "Up to 2
  hours" ended at 125, "may be long" started at 130. The steps now meet
  exactly. "May be long" was also a lie — it read as "no upper limit" but was
  built as "at least two hours"; it is called *Over 2 hours* now.

- **`watch_region` was sent on every series query and did nothing.** Without
  `with_watch_providers` beside it, TMDB ignores the parameter. Removed.

---

## 0.16.1 – 23.08.2026

### Fixed

- **An age-restricted account could see series rated above its age.** TMDB may
  list the same country more than once in a series' content ratings - Gravity
  Falls appears under DE twice, first "12", then "6". The summary per country
  took the last entry instead of the strictest one, so FSK 12 turned into
  FSK 6 and a six-year-old was shown the series. The movie branch a few lines
  above already did this correctly.

  The filter itself was never at fault: The Simpsons (one DE entry, FSK 12) was
  refused correctly all along. Only the summary was wrong, and only for series.
  This affects every age restriction, not just the child accounts added in
  0.16.0 - the setting has existed since 0.3.0.

---

## 0.16.0 – 23.08.2026

### New

- **Child accounts.** A parent can now create logins for their own children,
  in their profile under "Children" - name and password, no email address, no
  Plex account. Each child has an age, a set of categories and a language, all
  managed by the parent. The account is subordinate: it cannot change its own
  password, cannot add an address, and cannot reach a single adult part of the
  app. Creating them needs a permission the operator grants per account
  (Settings → Users → "May create child accounts"); the tab stays visible
  without it and explains what the feature does, with one button that files
  the request as a ticket. Deleting a parent deletes their children with them.

- **A view built for children.** A child signing in gets a completely separate
  app - its own bright colour world, three destinations, large tap targets, no
  bell, no tickets, no watchlist, no settings. The start page shows the
  enabled categories as picture tiles; behind each one sit all the titles at
  once, split into "You can watch these now" and "You can wish for these".
  Search stays inside the enabled categories. Everything is filtered by the
  child's age - and for movies the filter runs at TMDB itself, which is the
  difference between a full page and an empty one.

- **Wishes instead of requests.** A child does not request, it wishes. Nothing
  happens until the parent decides: approving turns the wish into an ordinary
  request **in the parent's name** - their quota, their storage, their usual
  approval path, with the operator deciding the download as always. Declining
  takes a short note that the child gets to read. The child sees its own list
  with four plain states: waiting, on its way, it is here, not this time.

- **"View as {child}".** A yellow button in every child's settings opens the
  child's app exactly as the child sees it - same component, same rules, only
  read-only. Checking what actually reaches a child should not require
  borrowing their password.

- **What's new, for the last five versions.** The update notice now keeps the
  notes for the last five versions and offers a switch per version, marking
  what has arrived since you last acknowledged one. Skipping a version no
  longer means never learning what was in it. Reachable any time from About →
  Everything that is new, not only in the days after an update.

### Changed

- **The per-account age restriction is gone from user management.** Anyone
  with a full account is treated as an adult; children get a child account,
  and their age is maintained by their parent. Two routes to the same lock
  were two places for it to drift apart. Existing accounts have their age
  cleared on the first start after the update - child accounts keep theirs.

- Notification mails gained a switch for children's wishes. It only appears
  for accounts that actually have an active child account.

### Fixed

- Profile tabs can be addressed directly again (`?reiter=…`), which is how the
  bell now jumps from a child's wish straight to the place it is decided.

---

## 0.15.0 – 23.08.2026

### New

- **Storage quotas: gigabytes instead of counts.** "Three films a week" sounds
  fair until one of them is 60 GB. Quotas can now be measured in occupied
  storage instead, and exactly one of the two currencies applies at a time -
  the choice sits at the top of Settings → Storage quotas, with a default
  limit for every account below it, refinable per account in user management
  (empty = the default, 0 = unlimited). Measuring runs in both modes, so you
  can watch for a while before you limit anything.

  The hard part of any storage quota is that space is not consumed per person,
  it is occupied jointly - so a personal GB account is always a convention.
  Nexview makes that convention explicit: your account covers what you brought
  into the house yourself and still claim. Everything already in the library
  at the first measuring run belongs to the **house inventory**, so every
  account starts at zero, and the operator can move any title there later -
  it then counts against nobody while the file stays exactly where it is.

  Every switch of the mode, in either direction, rebooks all attributed titles
  to the house and resets every account, because attribution runs even in
  count mode and nobody should be overdrawn on day one by a history they never
  knew was counting. A dialog states the real numbers first. The same
  mechanism is the emergency exit: "Reset and turn off" cleans up the whole
  state in one click, without touching code, container or a single file.

  A request is blocked only when the account is **already** overdrawn - if
  there is anything left, it goes through, because nobody can know in advance
  how large a file will be. The operator sees the requester's state in the
  approval list and is warned, not blocked.

  The feature carries an "In Dev" badge on purpose: it is being tried out in
  real operation. It ships switched off; if you never enable it, nothing of
  this appears anywhere.

- **My storage, and the watched eyes.** Everyone sees their own occupied space
  against their limit under Profile → Storage quota, and below it every title,
  largest first - because whoever is asked to make room must first see where
  the room went. An eye on each row answers the question behind every
  clean-up: green means watched, red means not yet, and for seasons green
  explicitly means *every* episode. Without a media-server link there is a
  question-mark eye with the reason, because a red eye would claim "never
  watched" where nobody can check. A "Watched only" filter shows the hand-back
  candidates at a glance.

- **Handing a title back, instead of being stuck with it.** "I don't need
  this" puts a title up for a decision - and nothing happens yet: it stays on
  disk and keeps counting until the operator has decided, otherwise handing
  back would be a free pass. For seasons the person states their wish right
  away: have it deleted, or keep the episodes and only stop the downloading.
  The operator's queue carries that wish on the row and offers three outcomes:
  to the house (file stays, account freed), delete (with the actual file list
  in view - the only step with no way back) or stop following. Whoever handed
  back is told what was decided.

  Because deleting exists now, a recycle bin belongs to it. It can be entered
  directly in Nexview and Radarr and Sonarr do the work; Nexview says before
  every deletion whether the files move there or are gone immediately. And the
  one condition without which none of this adds up: titles must stay in Radarr
  and Sonarr. Removing a title there while keeping the file creates something
  Nexview can measure but never delete again - a red box in the settings warns
  about exactly that.

- **Requesting single seasons.** Instead of only "the whole series", seasons
  can be picked individually - with checkboxes, several at once, plus a
  separate option for future seasons rather than that being silently included.
  Anything already there or requested is greyed out with the reason rather
  than hidden, and 4K and 1080p are kept apart: a running request in one tier
  no longer blocks the other.

- **Deleting an account is now a decision, not a side effect.** Users and
  approvers request deletion in their profile under Security; the request
  reaches the operator as a ticket. When the account is deleted, the operator
  decides about the estate with the list in view: a checkbox per title for
  "to the house" or delete, "mark all" for the common case, keep-or-delete per
  started season including whether to keep downloading, and open orders
  without a single file are cancelled. Nothing keeps downloading ownerless
  afterwards.

- **"Everything that's new" after an update.** Administrators get a strip at
  the top of the app once a new version is installed, and a window behind it
  that says in words what the update brought - each feature with the path to
  where it lives, the small stuff kept small at the bottom. "Got it, don't
  show again" stores the version rather than a flag, so the next update brings
  the hint back by itself. Users never see it: they did not install anything.

### Fixed

- **A season counts as downloaded only when all of its episodes are there.**
  Sonarr's "has file" is a statement about the whole series, which was the
  same thing while only whole series could be requested. With season requests
  it meant that three files in one season marked five seasons as finished at
  once - and sent five completion notices in the same second.

- **Notifications about seasons name the season** - in the bell, in the
  channels and by mail. Five identical "Baywatch" messages answered nothing.

- **Season monitoring repairs itself.** Sonarr's `addOptions.monitor: "none"`
  acts asynchronously and swept away the very season Nexview had just switched
  on, which left a request searching forever. Every poll now checks and
  rebuilds the monitoring from Nexview's own requests.

- **A 4K file in the regular Radarr is no longer mistaken for a separate 4K
  copy.** The media server measures the resolution of a file, not which
  instance manages it.

- **A title that vanished from Radarr or Sonarr no longer stays on
  "searching" forever** - the request is cancelled after a grace period, and
  the title becomes requestable again.

- **Free disk space no longer counts the same volume twice.**

- **Windows in the app have exactly one visible way out** instead of two.

---

## 0.14.0 – 21.08.2026

### New

- **Discord as a notification channel.** A webhook posts straight into one
  channel of your Discord server - no bot, no extra account, just the webhook
  URL from the channel's settings (Edit → Integrations → Webhooks). Messages
  arrive as embeds: the color carries the meaning (orange waiting, green
  available, red rejected), the poster shows as a thumbnail, the title links
  back into Nexview, and the sender wears the Nexview logo as its avatar. The
  URL is the secret here, so it is stored encrypted and only ever shown
  masked. Verification works like every push channel: a four-digit code in
  the test message proves that things really arrive before anything is saved.

- **A universal webhook channel.** Nexview sends every notification as a POST
  with a fixed JSON body - event type, urgency, title, text, poster and link -
  to any address you choose, with an optional Authorization header (stored
  encrypted). Built for Home Assistant, n8n, Node-RED and hand-rolled
  scripts: the receiver picks out whatever fields it needs. The confirmation
  code travels in the JSON's title field, readable wherever your requests
  land.

- **Apprise support - a channel Overseerr and Jellyseerr don't have.** Point
  Nexview at a self-hosted Apprise API and it forwards every notification to
  the services stored there: Signal, Matrix, SMS gateways and over a hundred
  more. Nexview only knows the server's address and a configuration key; the
  credentials of the target services never leave the Apprise server. Nexview's
  urgencies map onto Apprise's message types, and a mistyped or empty key is
  reported as the error it is - Apprise itself would happily answer "OK" to a
  key that delivers to nobody.

---

## 0.13.0 – 21.08.2026

### New

- **"Already watched" now works for everybody, not just the server owner.**
  So far the eye badge was reliable only for the account whose Plex access is
  stored in the settings. Everybody else was read from the server's playback
  history, which Plex caps at roughly 500 entries and which never hears about
  titles marked as watched by hand.

  Since the watchlist arrived, every Plex sign-in stores the person's own
  access, and the sync now reads their complete watched state straight from
  the library counters. The history remains only as a fallback for accounts
  that have never signed in with Plex. And what Plex says counts in both
  directions: removing a checkmark there removes the eye here too - except for
  titles that have left the library entirely, which keep it, because deleting
  a file does not undo having watched it.

  Getting there needed one more thing. Plex keeps two different things that
  both go by the name "token": the account token from signing in, which
  plex.tv accepts, and a separate access token per server, which is the only
  one a server accepts from a *shared* account. Both are the same for the
  owner, so nothing ever looked wrong while only the administrator's access
  was used - and for everybody else this had never worked at all. It was
  reported as "Plex no longer accepts your token", and signing in again did
  not help, because a fresh account token is the same wrong kind.

- **A red banner for whoever's Plex access really has expired**, under the menu
  on every page, with the sign-in happening right there - code and link
  included, because browsers block the popup often and on a phone almost
  always. Only the person affected sees it; nobody else can fix it. It clears
  the moment the sync succeeds again, not only after signing in, so a banner
  never outlives its cause.

- **Nexview now records how much space each person occupies.** Nothing is
  limited yet and nothing is deleted - this first step only measures and will
  only become visible in the interface with the next one. Sizes come from
  Radarr and Sonarr, which report them in answers Nexview already asks for, so
  it costs no extra requests. Shows are counted **per season**, which is the
  finest grain available without asking Sonarr once per series.

  The whole thing is off by default and switched on under *Settings → Storage
  quotas*. With it off, Nexview behaves as it did before: no tab, no card, no
  distribution, and nothing is measured either.

  Once on, everybody sees their own figure under *Profile → Storage*, largest
  item first, because the question anyone asks here is "where is my space?" -
  and a single show can weigh as much as two hundred films. Administrators
  see the distribution across everyone on the statistics page, every account
  listed even at zero, so nobody wonders why a name is missing.

  Everything already in the library when measuring starts belongs to the
  house and counts against nobody, so no account begins in the red. From then
  on whoever requested a title carries it, and a finished download is charged
  within the same minute rather than at the next hourly pass.

  A title removed from Radarr but kept in Plex keeps counting, because the
  space is still occupied - a common way of working is to download until the
  quality is right and then drop the entry from Radarr. For that case the
  file size is read from Plex as well, from a structure the library sync
  already walks through.

- **A bell notice (and, if you opt in, an e-mail) when Plex no longer
  accepts your stored access.** That happens after a password change or a
  "sign out everywhere" – and previously the watchlist and the watched sync
  just silently stopped. The notice arrives once per incident, links to the
  profile page where one new Plex sign-in fixes it, and the e-mail has its
  own opt-in switch under profile → notifications, visible only to linked
  accounts.

### Fixed

- **A request could become impossible to approve.** If the target folder was
  the approver's to choose, and the operator then switched to a fixed folder
  while a request was already waiting, the interface stopped offering the
  choice while the server kept demanding one. The request could then neither
  be approved nor repaired. Whether a folder is needed now depends solely on
  whether the request has one - the approver may always choose, whatever the
  rule says at the time.

- **The log names people, not placeholders.** "Plex no longer accepts the token
  of user" reads like a template; it now says "user (Mira)" where a display
  name exists. And a rejection from Plex records the actual HTTP status, so it
  is possible to tell "who are you" from "you may not" - that distinction had
  been thrown away, which made this whole class of problem undiagnosable.

- **The ticket and new-account mail switches finally send mail.** Both
  profile switches existed and were saved, and the outbox even recorded
  "mail wanted" – but no template was ever written for these two kinds of
  message, and the outbox silently discarded jobs it had no template for.
  Ticket mails (new ticket, replies, status changes – linking straight into
  the conversation) and the new-account notice for administrators now
  actually arrive; tests follow the delivery all the way to the finished
  mail so a switch without a template can never stay silent again.

---

## 0.12.0 – 20.08.2026

### New

- **Notifications: ntfy, Gotify, Telegram and e-mail as system channels.**
  Under Settings → Notifications an administrator points Nexview at the
  services that should hear about what happens – starting with requests
  waiting for approval, on the phone within seconds, poster attached and a
  link straight to the approval list. These are shared inboxes for the whole
  installation, deliberately separate from the personal ways (bell and
  personal e-mail) that everybody configures in their own profile.

  **As many targets as you like, on tiles.** One tile per inbox, plus a "+"
  tile to add another. Services with two levels get both of them: an ntfy
  server carries any number of topics, a Telegram bot any number of chats –
  the connection is stored once, the inboxes underneath choose their own
  language, urgency and events. Every tile has a power button to take a
  target out of service without deleting it; a disabled instance silences
  its inboxes with it.

  **A four-digit code decides whether a push target counts.** HTTP 200 from
  a push service only means "accepted", never "arrived" – a wrong topic, an
  app with no subscription, a muted notification are all answered politely,
  and nobody notices until the first real message fails to show up weeks
  later. So the test message carries a code, and only somebody who can type
  it back gets to save; setting up ntfy or Telegram creates instance and
  first inbox in one confirmed step. E-mail targets skip the code on
  purpose: behind a shared mailbox or an automation there may be nobody to
  read one.

  **Telegram sets itself up.** A built-in step-by-step guide covers the way
  from creating a bot at @BotFather to the first message; the token check
  fills in the bot's username, and "fetch chats from the bot" lists everyone
  who has written to it – no third-party ID bot, nothing to copy by hand.

  Underneath sits an outbox of its own with its own loop. Push notifications
  get the same reliability the e-mails have – three attempts, then the last
  error stays visible on the tile – but on a ten-second beat instead of the
  status poller's two minutes. And one message per *event* and inbox, not
  per recipient: a request waiting for three administrators appears once,
  not three times.

### Fixed

- **A Radarr/Sonarr timeout no longer counts as failure.** A timeout means
  the answer went missing, not the request: Sonarr had long created the
  series and started searching while Nexview recorded "failed" and refused a
  new request. Such requests now stay at "approved" and the status poller
  resolves the uncertainty on its own within minutes.
- **Failed, cancelled and deleted titles can be requested again.** The
  server accepted a new request all along – the interface just no longer
  offered a button for it, locking a title away forever after one mishap.
- **One failed media-server sync no longer swallows the mails of that
  round.** The database session was left mid-rollback, so the very next step
  in the same pass – sending mail – died of an error it had nothing to do
  with.

---

## 0.11.3 – 20.08.2026

### Fixed

- **The home page finally asks Plex.** Its two suggestion sections
  ("trending" and the curated picks) filtered "already there" using only
  Radarr/Sonarr and your own requests – the media server was never
  consulted. A film whose Radarr entry was removed but which still lives in
  Plex was offered as a suggestion, while search and detail pages correctly
  showed it as in the library. Two pages, two truths – reported for
  "Backrooms".

- **A namesake from the same year no longer inherits the library badge.**
  The title fallback of the media-server match treated "same name + same
  year" as "same film" – which made a four-minute short called "Backrooms"
  (2026) appear as in the library next to the real feature film. The fallback
  now only applies to Plex entries that carry no id at all (old agents);
  where the entry knows its TMDB id, a mere name match no longer counts.

- **A wrong secret key no longer fails silently.** All stored credentials
  are encrypted with NEXVIEW_SECRET_KEY (or the auto-generated
  data/secret.key). If that key changes – typically because the file was
  not inside the mounted volume when the container was recreated –
  decryption used to quietly return nothing: the Plex connection looked
  "gone", TMDB fell back to demo data, and nothing anywhere said why. There
  is now a plain-words warning in the log and a banner on the services page
  naming the cause and the fix.

- **The library sync log names both numbers.** "443 titles" next to 446
  entries in Plex looked like a loss; the log now says how many entries were
  folded because the same film lies in several libraries (1080p and 4K).

- **The mail switch "my request was decided" is hidden for approvers and
  admins** – whoever may approve never waits for a decision, so the switch
  could never do anything for them.

- **The people page now says "Search for a person"** instead of "Search for
  a title".

- **The log now answers the questions debugging kept asking.** A startup
  report states where the secret key comes from, whether data/secret.key
  exists, which stored secrets are readable, and the media-server connection
  state. Unreadable secrets are warned about by name, connecting logs each
  milestone and re-reads the saved settings to catch a save that did not
  stick, and disconnecting names who pressed the button.

---

## 0.11.1 – 20.08.2026

### Fixed

- **Times were shown two hours off.** The server stores timestamps in UTC but
  sent them without a timezone marker – and a date *with* a time but *without*
  a zone is read as local time by the browser, so the UTC number ended up on
  screen unchanged ("last checked 12:01" at 14:01). Timestamps from the server
  are now read as what they are and converted to the viewer's local time.

- **"Check now" for the media server library could disguise a failure as
  success.** If reading the Plex library failed – server unreachable from the
  container, token rejected – the button silently kept showing the old count
  and timestamp. There was no place where the cause could ever become
  visible. The button now reports the actual error in plain words; the hourly
  background sync still swallows failures so one outage cannot stop the rest
  of the run.

---

## 0.11.0 – 20.08.2026

### New

- **Your Plex watchlist, inside Nexview.** Under *Profile → Watchlist → Plex*
  everything you put on your Plex watchlist shows up as the same tiles you
  know from the catalogue, with the same badges – already downloaded,
  requested, 4K, watched. Clicking one opens the ordinary request dialog, so
  quota, approval, blocklist and age limit apply exactly as they do
  everywhere else.

  Nothing happens on its own: there is no background sync and no automatic
  requesting, every title takes a click. A filter narrows the list down to
  what is not there yet.

  An administrator switches the whole thing on under *Settings → Watchlists
  → Plex*; the tab only exists while a media server is connected, and it is
  off by default. Reading a watchlist requires the personal Plex token of the
  person it belongs to – the administrator's own access cannot see it – so
  Nexview now keeps that token (encrypted) whenever somebody links their Plex
  account or signs in with Plex. Installations updating from an earlier
  version have none yet, because it used to be discarded after the access
  check: there the page offers one Plex sign-in, and never asks again. The
  same path repairs a token Plex stops accepting.

  Only the account already linked to the profile may be used, so nobody can
  point Nexview at a stranger's watchlist and spend their quota on it. Plex
  does not name TMDB ids in the watchlist itself; Nexview looks each title up
  once and remembers the result, and says how many titles it could not match
  rather than dropping them silently. Requests started this way carry a
  "watchlist" badge and have their own tab in *My requests* and *All
  requests*.

- **Long request lists now come in pages.** *My requests* and *All requests*
  show twenty entries at a time, with back/next buttons underneath. The
  counts on the filter buttons still cover the whole list, not just the
  visible page, and switching a filter jumps back to page one. Approving all
  of a user's requests at once still covers every waiting request, not just
  the ones on the current page.

- **The watchlist page can switch between tiles and a list**, the same way
  the discover pages do.

- **The request button simply says "Request" now** instead of "Add to
  Radarr"/"Add to Sonarr" – what happens behind it is not the requester's
  concern.

### Fixed

- **A title kept only on the media server could be requested a second
  time.** The pages already showed such titles – files whose entry was
  removed from Radarr/Sonarr but which still live in Plex – as "in your
  library", but the server itself only asked Radarr/Sonarr before accepting
  a request. A stale browser cache was enough to start a duplicate download.
  The server now refuses, with the same per-instance logic the pages use: a
  4K-only copy does not block requesting the 1080p version, and vice versa.

- **Series without a TMDB id confused the calendar.** Sonarr and Radarr
  report `0` when they do not know a TMDB id, not an empty value – and that
  zero slipped through as if it were a real id. Affected entries could not be
  deduplicated against new releases, linked to a dead detail page, and
  disappeared entirely for age-restricted accounts. Measured on a real
  library: two out of 175 series. A zero now counts as "unknown".

---

## 0.10.0 – 20.08.2026

### New

- **A second Radarr/Sonarr for 4K.** Optional: enter a second instance under
  Settings → Services → Radarr (or Sonarr) and the same title can be requested
  once in 1080p and once in 4K — two files, two folders, two requests. Each
  instance keeps its own root folders and quality profiles, and Nexview refuses
  a profile or folder that does not belong to the chosen instance: the ids of
  the two instances collide, and Radarr accepts an unknown one without
  complaint. Per user there are three switches — request 4K movies, request 4K
  shows, 4K without approval — all off by default, and the blocked-profile list
  exists per instance. Cards gain a compact "4K" badge next to the usual one,
  the request dialog a Standard/4K switch. Enter no second address and none of
  this is visible anywhere.

- **The approver can pick the root folder.** A new setting hands the choice of
  root folder and quality profile to whoever approves a request, instead of the
  person making it. Meant for libraries split across several folders — sorted by
  genre, say — where the requester cannot know where a title belongs. Their
  request then arrives without a folder and always waits for approval, even if
  they normally have auto-approval; the approver picks both when approving, and
  a bulk approval asks once per media type. Anyone who may approve still picks
  when requesting: they would be the one deciding later anyway. Off by default —
  with it off, nothing about requesting or approving changes.

### Fixed

- **A show could inherit another show's episodes.** Matching against Sonarr
  fell back to the title alone whenever TMDB had no TVDB id — and a title is
  not unique. Reported for "Countdown" (1982), which picked up a completely
  different show of the same name in Sonarr and appeared as already downloaded,
  green ticks on thirteen episodes included, although the server had never held
  it. The fallback now also requires the year to match, with one year of
  tolerance for first-broadcast dates that differ between databases; without a
  year on either side the match is dropped. A missed title costs a duplicate
  download, a wrong one removes a title from the catalogue for good and nobody
  ever learns why.

- **A file deleted from Radarr stayed "already downloaded" forever.** The state
  of a request outranked the library, so a title removed from Radarr (or from
  Radarr *and* the media server) kept its badge and could never be requested
  again. Requests whose file has vanished now move to a state of their own,
  "deleted again", and the title becomes requestable. Delete it only from
  Radarr while keeping it in Plex and the badge stays — because it is still
  true.

- **A copy in the media server can now be told apart by resolution.** Plex
  reports the resolution of every file it holds; Nexview did not record it and
  therefore could not tell whether a copy outside Radarr was the 1080p or the
  4K version. It is recorded now, which gives the 4K axis the media-server
  fallback it never had. Where no second instance is configured, any copy still
  counts — there is only one axis to answer for.

- **The same film in two Plex libraries broke the whole sync.** Splitting 1080p
  and 4K into separate libraries is a common setup, and Plex gives the same
  film the same guid in both. The unique key rejected the second row and the
  import aborted — leaving Nexview with *no* media-server titles at all and
  showing a well-stocked library as entirely requestable. Both rows are now
  merged into one title carrying both resolutions.

- **A slow Radarr cost every page load fifteen seconds.** Nothing was recorded
  on failure, so each request started the timeout over; with two instances on
  one machine it added up and looked like "Radarr is not responding" although
  Radarr was merely busy. A failed instance is now left alone for 30 seconds.

- **"Recently downloaded" listed titles that were gone**, and the person page
  answered with an error whenever a 4K instance existed.

- **Root folder and quality profile now move together.** Setting one of them to
  "the approver decides" always deferred *both* — a request waits for the
  approver either way, and they then set both. The other setting was therefore
  doing nothing at all, silently: found on a real installation where "root
  folder: the requester picks" had no effect whatsoever for movies. Picking
  "the approver decides" now switches the other one along, with a note saying
  why, and switching back releases both. The server enforces the same pairing,
  so the stored configuration can no longer describe a state that does not
  exist.

---

## 0.9.0 – 19.08.2026

### New

- **A release calendar.** A new "Calendar" entry shows one calendar week at a
  time, grouped by day, with a year and week picker to jump anywhere. Each day
  separates two things: **your titles** — the episodes and movies already in
  your Radarr and Sonarr, marked "still missing" when they aired but the file
  never arrived — and **new releases** you do not have yet. Request and
  favourite straight from the calendar.

  Movie dates switch between **cinema** and **digital & disc**, and both are
  read for *your* region. That distinction matters more than it sounds: a film
  can open in cinemas in March and land digitally in June, and for a media
  server only the second date is actionable. TMDB filters on the regional date
  but reports the worldwide one, so the calendar reads the regional date back
  out of the detail response — which Nexview already fetches for every title,
  so this costs no extra requests.

  New releases are limited to the major studios by default (switchable to
  "known titles" or everything). For shows that means the big streaming
  services, restricted to scripted series, mini-series and documentaries: TMDB
  files every companion podcast, talk show and game show under the same
  network, and they made up roughly half the results. Productions from outside
  a handful of countries are left out as well — the streamers commission
  worldwide, and a Thai original is noise in a German calendar.

### Fixed

- **Watch history is now read per account.** Plex only returns the history of
  the account you ask with, and caps each answer at around 500 entries. A
  household with one heavy viewer therefore pushed everyone else out of the
  result entirely. Note that Plex records *playback* only — a title ticked off
  by hand leaves no trace there.

---

## 0.8.0 – 19.08.2026

### New

- **Titles already on your media server are recognised.** Nexview now reads
  what sits in your Plex library and spots what never came through
  Radarr/Sonarr — a file copied by hand, or a collection that predates the
  *arr setup. Those titles show as "In library" and cannot be requested a
  second time. The sync runs hourly in the background; the settings show how
  many titles are indexed, when it last ran, and offer a "Sync now" button.

  Matching goes by TMDB id, then TVDB id, then title — and always checks the
  year as well. That is not caution for its own sake: in a real library of
  3509 films, exactly one carried a **wrong** TMDB id, pointing at an entirely
  different film. Without the year check, anyone searching for that other film
  would have been told they already own it. A missed title costs a duplicate
  download; a false one takes a title out of the catalogue for good, with no
  visible reason.

- **You can see what you already watched.** Titles you have seen on your media
  server carry a small "Watched" marker next to their status. Everyone sees
  only their own — what one person watched is nobody else's business — and the
  marker sits beside the status rather than replacing it, so "already
  downloaded" stays visible.

  Two sources feed it, and both are needed: for the account whose access is
  stored, the counter Plex keeps on each title, which is complete; for
  everyone else the playback history, which Plex only keeps for a while.
  Measured on a real server: the history held 38 films, the counters 354. For
  shows, one watched episode marks the show.

---

## 0.7.0 – 19.08.2026

### New

- **Sign in with Plex.** Connect your Plex server once and your household can
  sign in with their Plex account instead of a Nexview password. Only people
  who actually have access to your library get in — that is checked against
  the server's own identifier, so a stranger's Plex account is turned away
  even though it authenticates fine.

- **Connect by picking your server.** Setting it up needs no token hunting:
  the administrator signs in with Plex and chooses a server from a list. His
  own account is linked in the same step — otherwise his first Plex sign-in
  would have created a *second*, ordinary account whenever his Plex address
  differs from his Nexview one.

- **Link an existing account.** Everyone already invited can connect their
  Plex account under Profile → Security, and keeps signing in with a password
  as well. Both ways lead into the same account. Accounts created through Plex
  have no password at first; the profile offers to set one and refuses to
  unlink while that would lock you out.

- **New accounts on your terms.** Anyone with library access can get an
  account on first sign-in, with the role, quota and age limit you set in
  advance — or you turn that off and keep invitations mandatory. New accounts
  never get automatic approval, and "administrator" cannot be a default role.
  You are notified in the bell, optionally by mail, whenever an account
  appears.

- **Deleting a user now sticks.** Removing someone who signed in through Plex
  blocks that Plex account from creating a new one. Without it, deleting was
  pointless — they would simply sign in again. The block outlives the account
  and can be lifted in the settings.

- **Directing and writing show up in a filmography.** A person's page used to
  list only what they acted in, so a director's page showed their cameos
  instead of the films they made. Directing, writing, screenplay and story
  credits now appear alongside the acting roles, labelled as such. One entry
  per title: the work itself wins over a cameo in the same film, and directing
  wins over writing when someone did both.

### Changed

- **Settings are sorted by service.** "Services" now has a second row of
  buttons — General, TMDB, Radarr, Sonarr, Plex — instead of five blocks you
  had to scroll past. Region, language and demo data live under "General",
  since they belong to no single service.

- **"Users may choose the folder" is now set per service.** Movies and shows
  have different folder layouts, so wanting fixed paths for shows no longer
  forces them on movies. The switch sits with Radarr and Sonarr respectively,
  right above the folder it governs. Existing installations keep whatever the
  old shared switch was set to.

### Under the hood

- The media-server connection sits behind one interface with Plex as the first
  adapter, so Jellyfin and Emby can be added later without rework. Nothing
  outside that package knows which provider is in use — the database columns
  and settings are provider-neutral too.
- Only servers you own are offered when connecting. Ones merely shared with
  you are hidden and counted, because picking one would tie sign-in to the
  wrong circle of people and break watched-state later. The chosen address is
  probed before it is stored; if nothing answers you are told, and sign-in
  still works, because that runs through Plex rather than the server.
- Prepared but not built: detecting titles added to the server outside
  Radarr/Sonarr, and a per-user "already watched" marker.

---

## 0.6.0 – 18.08.2026

### New

- **People section.** A new "People" entry in the main menu opens a page to
  browse popular actors and search anyone by name, with "Load more" to page
  through. Three buttons — Actors, Directing, Writing — filter the search by
  craft, since TMDB has no "popular directors" list to browse (measured: 1 in
  100). Clicking a person opens the existing page with their photo, bio and
  full filmography.

- **Favourite people.** People can be hearted like titles — on the People
  page, in search results and on a person's page. "Favourites" now has two
  sections, one for movies & shows and one for people. And the curated home
  row now blends in the best films and shows of your hearted actors, alongside
  the recommendations from your favourite titles.

- **Where to stream.** Title pages now show which providers carry a title in
  the viewer's own region — grouped into subscription, free, rent and buy,
  with the provider logos. Each user sees their own region: a US account gets
  the US list, a DE account the German one, from the same TMDB response. The
  data was already being fetched from TMDB and simply not shown. As required,
  it is attributed to JustWatch with a link to their overview.

---

## 0.5.0 – 18.08.2026

### New

- **Light mode.** A moon/sun toggle in the header (also on the sign-in page)
  switches the whole interface between dark and light. The choice belongs to
  the account, not the browser: it is stored in the profile, so everyone in
  the household has their own default and finds it again on every device. It
  can also be set in the profile next to language and region. Not a single one
  of the ~980 colour usages was touched — only the ~25 colour values behind the
  `ink`/`mist`/`accent` roles are swapped, plus a darker red for text on white.
  Backdrop images are dimmed rather than washed out in light mode.

### Fixed

- Three colour steps (`mist-200`, `mist-400`, `accent-300`) were used in ~20
  places but never defined, so Tailwind emitted no rule and the text silently
  inherited its parent's colour. Invisible in dark mode; it made a detail
  page's tagline unreadable. Now defined in both palettes.
- On phones the header wordmark now collapses to the logo mark alone, leaving
  room for the extra toggle without crowding bell, language switch and menu.

---

## 0.4.3 – 18.08.2026

### New

- **"Show me others" under the suggestions.** If nothing under *You might also
  like* appeals, a button fetches the next twelve titles. The supply comes from
  two TMDB lists: the recommendations (what people liked who liked this title)
  and the similar titles (same genres and keywords). Measured against real
  data that gives four to seven rounds per title — even for completely unknown
  films, where TMDB only knows a handful of recommendations. Once the supply
  runs out, it starts over from the beginning.

### Fixed

- **The phone view went through a full pass** (360/390/430 px, all 20 views).
  Until now things were cut off in places where wrapping would have been right:
  - In *My requests* and *All requests* the title shrank to a single character
    ("S."), because the state and the button claimed the same line. On narrow
    screens the title now stands alone on the first line, with the label and
    the button beneath it.
  - Fifteen grids had no explicit base column. The implicit track is as wide as
    its widest content, not as wide as the screen — which is what let the home
    page be pushed sideways.
  - Tile titles on the home page, in the list view and under *Liked* now run
    over two lines instead of breaking off halfway.
  - The state label on the poster is no longer squeezed. If it does not fit
    next to the rating, the rating drops a line — before that, "Already
    downloaded" broke across the middle of the image.
  - Where a poster was missing, the title stood in the box as a substitute —
    but only as wide as its longest word, so it was cut off left and right. It
    wraps now.
- Two missing translations: the *Approved* state (`status.approved`) between
  approval and hand-off to Radarr/Sonarr, and the note under the public address
  in the setup wizard.
- After sending a request, the title page still said *Add to Radarr*, although
  the request had long since started. The same held for filmographies, category
  lists and the home page: until now only the tile lists were reloaded. Which
  views show the state of a request is now written down in exactly one place
  (`lib/refresh.ts`) — and everything listed there is refreshed after every
  change.

---

## 0.4.2 – 18.08.2026

### Fixed

- On a closed ticket the administrator still saw the sentence saying that a
  reply from the user would reopen it — which had stopped being true when the
  rule changed.
- The administrator could write a ticket to themselves. A recipient is now
  required.
- *Report a problem* also appeared for the administrator, although they are the
  person one reports to. Hidden for them.

---

## 0.4.1 – 18.08.2026

### New

- **The administrator can write to a user.** When opening a ticket they pick
  the recipient from a list; the ticket then belongs to the person written to,
  who finds it among their own and can reply. Who wrote it stands in the
  header. Until now the post only went one way.

---

## 0.4.0 – 18.08.2026

### New

- **Ticket centre.** Users open tickets with a subject and a text; everyone
  sees only their own. The administrator sees all of them, is told about them
  through the bell, replies, can amend their replies and can set the state to
  *Open*, *In progress* or *Closed*.

  An **approver is explicitly not an administrator** here: they decide about
  requests, but they see no one else's tickets. Anyone opening someone else's
  ticket is told "does not exist" rather than "forbidden" — a "forbidden" would
  already be the information that this number exists.

  **Closed means closed for the user.** They still see the history, but the
  reply box disappears; anyone who has more to say opens a new ticket. The
  administrator may still leave an addendum afterwards, without having to
  reopen the ticket for it.

  **Tidying up:** the administrator can delete closed tickets, one at a time or
  in a batch. Open ones cannot be deleted — anyone who wants one gone closes it
  first. That way the decision is a deliberate one, taken in two steps.

  Everyone may edit their **own** messages; that something was changed is
  visible afterwards. Nothing is deleted — a history with gaps is no longer
  readable.

  Every title page has *Report a problem*: the ticket then carries the
  reference by itself, nobody has to type the name out.

  The rating with a comment on finished downloads is untouched by all this — it
  sticks to the title, the ticket is for everything else.


- **Blocklist.** The administrator can block titles: nobody can request them
  any more, and they do not go to Radarr or Sonarr. Unlike with the age limit
  they stay **visible** — findable through search and discovery, carrying the
  *Blocked* badge and without a shopping cart. Anyone looking for one should
  get the answer, instead of requesting it three times in vain.

  When rejecting a request Nexview asks whether the title should go on the list
  at the same time — **only for the administrator**. An approver decides about
  the single request; whether a title belongs in the library at all is the
  operator's business. The server turns it away as well, not just the interface.

  The overview sits under *Settings → Blocklist*, complete with the reason and
  a button to release it again. Blocked is blocked for the administrator too:
  anyone who wants the title after all releases it — a deliberate step that can
  be followed afterwards.

- **Age limit per user.** The administrator decides whether an account is
  limited and how old the person is; only what is cleared for at most that age
  is then shown. Blocked titles disappear completely — from discovery, search,
  recommendations, filmographies, the home page and their own favourites.
  Requesting is turned away on the server as well, not just the button hidden.

  What counts is the rating of a country that **only the administrator** sets —
  separate from the region everyone may choose for themselves. Otherwise the
  limited person could simply set a country in which the title is not rated,
  and would be past the block. Where a rating for the chosen country is
  missing, the strictest of all countries applies.

  Titles with **no rating at all** stay hidden by default — "no proof, no
  entry". That can be switched off per user, because new titles are usually not
  rated anywhere yet: measured, the discovery page shrank from 20 entries to 2,
  and with unrated titles allowed it was 10. For a 16-year-old that may be
  acceptable, for a 6-year-old it is not — hence the choice instead of a fixed
  rule.

  Clearances from over 30 countries are translated into a minimum age for this
  — "FSK 12", "PG-13", "MA15+", "K-16" and "M/12" all mean the same thing. The
  mapping covers 97 % of the labels that occur in practice; where it would be
  uncertain, it deliberately does not guess.

  The block only works inside Nexview. Through Plex, Jellyfin or straight off
  the file share, everything stays reachable.
- **The language can be chosen in the profile**, together with the region in
  the *Language & region* tab (previously called *Discover*). The switch at the
  top of the header stays for switching quickly; in the profile the choice
  applies when you save, like every other setting.

### Fixed

- **Switching the language did not change the texts.** Titles and plots stayed
  in the language loaded first until you reloaded the page — the queries in the
  browser remembered their result without the language. They are now refetched
  centrally.
- **The genres stayed in the old language**, even once titles and plots had
  switched over: the cache for the detail data the genre names come from did
  not have the language in its key.

---

## 0.2.0 – 17.08.2026

### New

- **About page** in the footer: installed version, source, licence.
  Administrators also see there when a newer version is available — for that
  Nexview asks GitHub at most once a day. Can be switched off.
- **Email notifications**, four events switchable one by one: download
  finished, request decided, request waiting for approval, new rating or a
  reply to one. Everything is off by default; everyone can switch them on for
  themselves in their profile. The bell in the app is untouched by this.
- **Profile in tabs**: account, notifications, discover, security.
- **Region as a personal default** for the filter bar.
- **Season-by-season series requests.** Instead of the whole series, a single
  season can be requested. If the series is already running it is not created
  again — only the wanted season is added, and exactly that one is searched
  for. Counts as one request against the quota.
- **Root folder:** the administrator decides whether users may choose it when
  requesting. If not, a folder set by them applies to everyone. That is
  enforced on the server, not just hidden in the interface.
- **A detail page per title** instead of only a small window: cast with photos,
  directing, writing, studios, keywords, budget, recommendations — and for
  series the seasons to unfold, with all episodes and a note on which of them
  are already there.
- **Person pages**: a click on an actor shows their photo, biography and their
  best-known titles, each with its state and a direct way to request it.
- **Trailers** straight inside Nexview, where TMDB knows one. Embedded through
  the data-frugal YouTube address; the connection is only made when you play it.
- **Keywords and studios are clickable** and lead to a list of every title
  carrying them — for films as for series.
- A click on a tile or a list row now opens the detail page. For requesting
  quickly there is a shopping cart right on the title.

- **New home page**: a slider of popular suggestions at the top (large
  backdrop, cover, short plot) and smaller tiles with more of them below.
  Titles that have not been released yet carry their release date clearly.
  Anything already in the library or already requested does not appear at all.
  Below that, the most recently downloaded titles as a slider.
- **Acknowledgements on the about page**: data sources (TMDB, Radarr/Sonarr,
  YouTube) and the building blocks used, each with its licence.

- **Ratings from IMDb, Rotten Tomatoes and Metacritic** for films — on the
  tiles, in the list and on the detail page. The values come from Radarr, which
  supplies them anyway; so it needs no further service and no further key. For
  series there are none: Sonarr only supplies a single combined score with no
  breakdown. The badges are clickable and lead to the respective page.

- **Favourites**: every title has a heart — on the tile, in the list and on the
  detail page. The **Liked** menu entry shows every mark and lets you remove
  them again; it only appears once there is something to see.
- **"Curated for you"** on the home page: recommendations built from your own
  favourites, with cover and short plot. Whatever turns up in the
  recommendation lists of several favourites comes first — a single hit is
  chance, a repeated one is a statement. Only what the library is still missing
  is shown. Without favourites, it tells you how to make some.

### Changed

- The **language of the film texts follows the interface language**. Switching
  to English now gets you English titles and descriptions too.
- The administrator's **default language** applies to newly invited accounts
  and to invitation mails. Before, the mail followed the language of the
  inviting administrator.
- `latest` in the registry now points only at released versions. The
  development state sits under `main`.

### Fixed

- **An update from an older version could stop the container from starting.**
  When adding missing columns, Nexview produced invalid SQL as soon as a column
  had an enumeration or a timestamp as its default. Both affected core columns
  of the user table.
- Before every change to the database, Nexview now puts a copy under
  `/data/sicherungen/` (the five most recent are kept).
- The cache did not tell film texts apart by language — one user could end up
  seeing another one's version.
- The container sets up the permissions on the data directory itself at start.
  On a NAS the start used to fail on the folder permissions.
- A root folder sent along with a request was taken over unchecked. Now it has
  to genuinely exist in Radarr or Sonarr.
- The save button on the display name was clickable even without a change.

---

## 0.1.0 – 17.08.2026

First released version: discovery through TMDB, matching against
Radarr/Sonarr, requests with approval and quotas, three roles, status
tracking, notifications, ratings, statistics, accounts by invitation only,
German and English.
