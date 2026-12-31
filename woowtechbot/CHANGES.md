# Distribution changes

Derived from OpenMausBot v0.1.219, commit 134287231845c07d3a8129e413a1346f06d968f6. 0.1.7 was built on
v0.1.207, commit 9bb446bd024cec72cb7fc635a034b8de3aa86ae6, and the release candidates before 0.1.7 on v0.1.169,
commit b832de78c43c8d76e92d6f50fb1a8d33be364480.

- 0.1.14: Customer turns (Bot API and LINE threads) on the chat-completions engines, and bot memory (new shared patch
  0052-customer-turn-answers.patch on top of 0051). Owner threads are unchanged. Fixed: on a customer's turn whose
  only tool is the question tool, the "announced action" check is skipped, so an ordinary reply is no longer
  replaced by the failure notice; a plain-text answer after a failed, unknown or refused tool call is delivered,
  and five rounds in a row of nothing but failed calls or refused questions end the turn; the model's reasoning is
  never used as the reply (a reasoning-only completion is an empty answer) and inline <think> blocks are removed
  from the answer unless written as inline code. Security: nothing from a Bot API or LINE conversation goes into
  the bot's memory any more (per-turn memory log, capture, restored captures, nightly consolidation, Hindsight
  retain, and the Team Cloud "save to memory" action, which now answers 409), including turns the owner or a team
  member typed in such a conversation; before, those turns could be consolidated into MEMORY.md, which is given to
  the model in every later customer's turn. Memory written by earlier versions is not cleaned up. Bot API callers
  now get the answer where they got 502 in the first two cases, and 502 where they got the reasoning as a reply.
- 0.1.13: Security fix for confined turns (new shared patch 0051-guest-turn-confinement.patch on top of 0049).
  Fixed, present upstream: when a bot runs on the Codex engine, a customer's turn (Bot API, LINE, a Cloud guest, a
  link-limited turn) started the MCP servers declared in the owner's own Codex config.toml, and a read-only tool
  there ran without approval, so its content could reach the customer. Such turns now start none of the owner's
  config.toml or folder-level .codex/config.toml MCP servers and get no owner hooks, notify program, personal
  skills or Codex memory summary; a turn is refused if Codex still reports an enabled MCP server the app did not
  mount. Servers the bot mounts itself are unchanged. Claude confined turns always keep --strict-mcp-config and
  --setting-sources project, whatever features.claudeUserMcp or OMB_CLAUDE_INHERIT_USER_CONFIG say. The owner's own
  threads launch both engines with unchanged arguments. LINE: the saved channels are read before any route serves,
  so the first moments after start no longer answer deliveries with 404 or let a connect overwrite the other
  bots' saved channels; deliveries with events get 503 until the channel has started. Known: the owner's personal
  AGENTS.md and custom agent role texts still reach a customer's Codex turn when Codex runs in the owner's own
  home.
- 0.1.12: LINE channel security fixes and small repairs (new shared patch 0049-line-channel-fixes.patch on top of
  0039). Fixed: in 0.1.10 and 0.1.11 a customer's message that made the engine ask for approval (writing a file, a
  web search, or the bot's own question tool) opened a card for the owner and held one of the bot's parallel
  conversation places until the owner answered it, so a few such messages could leave every other customer with
  the "busy" line. On a LINE conversation such requests are now refused at once, the engine is told to answer in
  plain text, and the conversation keeps its context; a turn that still waits is stopped. Ordinary Bot API calls
  are unchanged. The card and the docs no longer say the bot may search the web. Also: blocking and re-adding the
  account resets neither a customer's pace nor the one-turn-at-a-time rule; a save the disk refused is retried, so
  a disconnected channel does not come back after a restart; the busy notice is sent once a minute per customer; a
  token renewed after a disconnect is revoked; the webhook door refuses malformed signatures and oversized
  declared lengths before reading and gives a body ten seconds; Activity records changes to the push limit and to
  the lines customers read. Repairs to known limits of 0.1.11: a give-back that writes nothing says so on the
  card; an address of this add-on's own saved by an older version is never offered for give-back (an account
  taken over from another woowtechbot server under 0.1.10/0.1.11 therefore loses the give-back button); a failed
  save's error ends when a field is edited or the values are saved; older LINE messages are captioned "Sent
  through LINE"; an old connection takes its time zone at the first press that names one; give-back and takeover
  pressed together are handled in order.
- 0.1.11: LINE channel follow-up (shared patch 0039 v4). Fixed: a customer who blocks the account, or a channel that
  is disconnected, while an answer is on its way is no longer counted, pushed to or given a new turn. Push limits
  count by the connecting person's time zone (a channel connected under 0.1.10 takes the zone of whoever next
  presses "Check again"), one per push call as LINE bills them, are reserved before sending, and a customer who
  leaves and returns keeps today's count. The card: buttons no longer wrap, visible field labels, the "another
  service has this account" notice stands under the account with "Not stored at LINE yet", the time of the last
  check is shown and signed deliveries update the status, the disconnect confirmation explains a plain disconnect,
  counters reload twice a minute. Customers' messages are captioned "Sent through LINE" (an optional message field;
  messages stored earlier keep the Bot API caption). Reconnecting the same account no longer takes this server's
  own earlier address for another service. Webhook ownership is stricter: checks of one channel run one at a time,
  the check a delivery starts only reads, the service given back is the one replaced last and LINE's address is read
  first (an address the owner has since pointed elsewhere is left alone), and no give-back is offered while another
  service holds the account. The card's reloads are background reads, and "ready" is said only of a checked account. The core is still OpenMausBot 0.1.219; the data format is unchanged.
- 0.1.10: a LINE channel. A bot can answer the customers of a LINE Official Account directly. In the bot's Connect
  page (Bot settings: Access), the LINE card takes the account's Channel ID and Channel secret, stores the webhook
  address at LINE and has LINE call it once. It needs `public_url` to be an https address LINE can reach, with
  `/hooks/` open to the internet, and the add-on must reach api.line.me. Every delivery is checked against LINE's
  signature before anything is read from it. Each customer has a conversation of their own, handled like a Bot API
  call: the bot answers from its instructions and memory, may search the web (not since 0.1.12, see above), and cannot read files or other
  conversations, use connected apps or run commands. Only
  one-to-one text is answered. An answer that takes longer than LINE's reply token lasts asks the customer to write
  again, or is sent as a push message where the owner switches that on, up to a monthly limit shown on the card (200
  to begin with) and 20 a day for one customer. An account whose webhook already points at another service is left
  alone until the owner presses "Use this bot instead", and disconnecting can give the webhook back. The Channel
  secret is sealed at rest and is left out of woowtechbot's own workspace backups; a Home Assistant backup is the
  whole of /data, sealed file and key together, so it does hold the secret. Shared patch 0039-line-channel.patch; OpenMausBot itself has no
  LINE channel. The core is still OpenMausBot 0.1.219 and the data format is unchanged.
- 0.1.9: two edge cases of the protected Odoo MCP sync. With no protected Odoo connection
  turned on, a clean-up of an entry left from an earlier setting that times out or is refused (or finds a server of
  the same name that the add-on does not manage) is now a warning: the add-on keeps running, keeps the entry and tries
  again on the next start, instead of exiting with code 1. With a connection turned on, the add-on records an entry it
  created but has not enabled yet in /data/.woowtechbot-managed-mcp-pending.json (OpenMausBot creates new MCP servers
  disabled, so adding takes a second request); if that second request timed out or was refused, the next start
  enables the entry instead of keeping it off as if the owner had turned it off. An entry the owner turns off stays off.
- 0.1.9: every add-on option is optional, so a fresh installation starts with nothing filled
  in (options.json can be {}). ingress_origin, public_url, llm_gw_enabled, llm_gw_upstream, llm_gw_max_tokens,
  android_push_enabled and android_push_relay_url are now optional in the schema (str?, bool?, int(...)?; no null
  defaults, which Supervisor rejects even for optional options). Without ingress_origin the HA address is automatic:
  each Ingress request's Host names it, a browser Origin must be that same host, writes must carry an Origin, Ingress
  pages are framed with frame-ancestors 'self', the pairing link is relative to the Ingress page and the HA
  administrator check asks Core at the fixed internal http://homeassistant:8123, then http://homeassistant
  (HA Core 2026.12 on HAOS 18.4 redirects 8123 to port 80, which a WebSocket does not follow; never an address from the request);
  a malformed ingress_origin falls back to automatic. Without public_url the browser works and only phone pairing
  asks for it (unchanged); a malformed one counts as empty. A feature that is switched on, or partly filled in, but
  misses a field or has a malformed one no longer stops the add-on with exit code 1 (Android push, company sign-in
  mail relay with or without Cloudflare Access, the model output limit gateway, an out-of-range output limit, an Odoo
  MCP private URL, the separate published-sites URL, a malformed first administrator email): that feature stays off,
  the log gets one line "settings: <option> is off: <reason>" and the HA pairing page lists "XX 未啟用：<reason>". The
  reasons are fixed text and never contain a token, password or private URL. Without first_admin_email the HA
  administrator who signs in with a one-time code from the HA pairing page gets an administrator session (this was
  already the case; it is now tested and documented). An internal problem (no maus user, a symlinked data directory,
  a broken config.json) still stops the add-on. verify-image.sh now starts every image variant with options.json {}.
- 0.1.8: the base moves from OpenMausBot v0.1.207 to v0.1.219. Unlike 0.1.7, upstream's data format stays the
  same (format 2), so the first start does not convert /data/.openmausbot and logs no data format notice. Taking a
  Home Assistant backup before the update is still advised; going back from 0.1.8 to 0.1.7 has not been tried on a
  real installation, and restoring the pre-update backup remains the reliable way back. Upstream's changes in
  between include: attachments refuse symbolic links; attachment contents and external research tool output are
  marked as untrusted data; the safety floor blocks piping a download into a shell; MCP and connector redirects no
  longer carry the key; three dependencies with published advisories are upgraded; secret redaction fixes, also
  for speech; published page ids are bound to their bot; long commands and replies no longer stall the server;
  smoother typing and streaming in long chats; faster start with many conversations; replies kept across a
  reconnect; Claude Opus 5.6 and Sonnet 5.6 with a 1M context; a notice when a model is retired; automatic
  shortening for vLLM, OpenRouter and DeepSeek; a team inbox, team usage limits and a spending page, department
  note review (the new team layout of 0.1.219 can be switched back in Settings); page-layout Word previews; a
  larger attachment store: the total space all stored attachments may take on this installation (not the size of
  one file) is 4 GB by default instead of 512 MB, and Settings, Data, Storage (shown once Advanced mode, at the
  bottom of the Settings list, is on) offers Default (4 GB) or 1, 2, 4,
  8, 16, 32 or 64 GB; at that ceiling a new upload is refused and nothing is deleted automatically (the same page
  can clear attachments). The store lives in /data, so it is part of the
  add-on's backup; and several Antigravity fixes. Some of these only appear in particular deployments. The seven patches of 0.1.7 were ported to this upstream version in the same order and
  are shared with the PaaS, Podman and desktop editions (core.lock.json). Clicking a Word file name opens upstream's
  page-layout preview; the plain-text preview stays as a second button. Behind Ingress, 0.1.219's new pairing
  destination (a signed-in browser changing customers goes to the customers page) stays below the Ingress path.
  Claude Code (2.1.337) and Codex (0.172.0) are unchanged. The candidate image verification also runs the
  document_read smoke (a PDF, an XLSX and a CSV through a real upload, tool call and parser, driven by a scripted
  loopback model) next to the file generation and file delivery smokes.
  Branding: the account page's title is "Your woowtechbot account" (was "Your MausBot account"; signing in to
  upstream's account service still names MausBot, whose service it is). "What's new", "Send feedback" and the
  release notes in About open this add-on's repository (github.com/WOOWTECH/Woow_ha_woowtechbot_add_on: its
  releases and its issues) instead of upstream's releases and Discord. About's GitHub link opens this add-on's
  repository too, and a separate OpenMausBot link opens upstream's; documentation and licence still link upstream,
  and the attribution to OpenMausBot under the Apache License 2.0 stays. About's first line reads "woowtechbot 0.1.8
  (core OpenMausBot 0.1.219)". The image sets OMB_PRODUCT_REPOSITORY and OMB_EDITION_VERSION (the add-on version)
  for this, and the candidate verification checks that the server reports both.
  Supply chain: the file that the release of micromamba 2.10.0-0 on GitHub served was replaced with different bytes
  on 2026-12-18, so the tool bundles (amd64 and aarch64) now take the same micromamba executable from conda-forge's
  build of that version (micromamba-2.10.0-0.tar.bz2, member bin/micromamba). Both the archive's SHA-256 (pinned in
  toolchain/locks/sources.json and toolchain/aarch64/locks/sources.json) and the executable's (pinned in the audited
  manifest and SHA256SUMS, unchanged) are checked before the bundle is built, so the image carries the same
  executable as 0.1.7; the replaced GitHub file is not used.
  The phone card of Add a device names upstream's phone app: "Scan a code with the MausBot phone app", made by the
  upstream open-source project (never "the woowtechbot phone app"); the brand scan stops a build with another
  such sentence that is not on the list of upstream app keys. These two sentences show in English in the 18
  languages other than English, Simplified and Traditional Chinese for now. The remaining 143 Traditional Chinese
  strings (devices, customers, skill scan warnings and a few more) are translated, so every interface string has
  one. Where the host has no file renderer, generate_file is left out of the bots' tool list: both full images
  have one and behave as before, while the aarch64 Lite image, which listed the tool and answered 503 to it, no
  longer lists it.
  document_read likewise describes only the formats the host can read: the full images read PDF, XLSX and the text
  formats as before, while the Lite image, which has no PDF or Excel reader, says it reads CSV, TSV, TXT, MD and
  JSON and cannot read PDF or XLSX, and answers a PDF or XLSX request with that explanation instead of failing.
  The file delivery smoke now recognises every incident report the server sends to the Chief bot after the expected
  missing-file refusal (from the harness itself or relayed by a bot), so it no longer depends on the Chief's turn
  stopping early for another reason; a self-test of that filter runs in scripts/check.sh.
  A slow start no longer stops the add-on (present since the protected Odoo connections were added, so also in
  0.1.7). The launcher used to give the server 60 seconds to answer the protected Odoo MCP sync and then exit with
  code 1, even with no Odoo connection turned on; on a slow machine (seen twice on an emulated aarch64 Home
  Assistant OS, possible on a Raspberry Pi's first start) the Supervisor then marked the add-on as failed. Now, with
  no connection turned on, startup does not wait at all (an entry left from an earlier setting is still removed in
  the background); with connections turned on and the server not ready after 60 seconds, the launcher logs a warning,
  keeps the MCP connections the server already has and retries in the background (5, 10, 20, 40 and 80 seconds, then
  every 160 seconds, eight retries, about 15 minutes) before giving up until the next start, without stopping. A
  real problem still stops the start as before: an invalid WOOWTECHBOT_MANAGED_MCP_JSON, a name conflict with an MCP
  server the add-on does not manage, or a change the server refuses.
  Validation: the code review and the tests of this release were done by AI agents, not by a human reviewer. The
  tests ran on GitHub runners: the official Home Assistant OS 18.4 image in QEMU with its real Supervisor and HA Core
  covered, on amd64, a fresh install, the sidebar (Ingress), file generation and reading, a backup and restore,
  uninstalling, and the update from 0.1.7 to 0.1.8 with the data kept; on aarch64 the same official HAOS ran emulated
  (the runner has no hardware virtualisation) and covered the Lite image's install, first start and tool list; the
  full aarch64 image was tested as a container on a native arm64 runner (tools, file generation, reading, About).
  Real hardware such as a Raspberry Pi has not been tested yet; that follows after the release.

- 0.1.7: the base moves from OpenMausBot v0.1.169 to v0.1.207, so everything upstream changed in between reaches the
  add-on. Update only after taking a Home Assistant backup: the first start of this version converts the data folder
  (/data/.openmausbot) to a data format that the earlier versions of this add-on cannot read (they refuse to start on
  it), so the only way back is the backup taken before the update. The add-on's backup is a cold one and holds all of
  /data and the add-on's options; the add-on maps no other folder. Before the first start on data an earlier version
  left, the add-on logs a notice about this (an English and a Chinese line), and DOCS.md says it under "資料與備份".
  Claude Code is 2.1.337 and Codex 0.172.0 (were 2.1.327 and 0.170.0), and the image's copies are the ones in use
  unless the data folder holds a newer one (OMB_IMAGE_ENGINES=1). The bots' own commands run without bubblewrap, as
  the browser already does (OMB_BOT_BOX=0), and conversations are kept in the JSON files alone (OMB_THREAD_ROWS=off).
  Grok Build is not in the image: its engine needs Cursor's @cursor/sdk, which is proprietary, so the build removes it
  and the engine shows as unavailable. The Claude engine's own SDK is in the image (/app/duckdb), which the add-on
  image now replaces together with the server and the page. Behind Home Assistant's Ingress, the addresses the page
  sets on links, images, media, frames and scripts, new Audio(...) and window.open stay below the Ingress path, and
  the page stays in Home Assistant's frame after the browser revalidated it (the answer 304 carries the same framing
  policy as the page). The model output limit gateway logs when the model service answered with a redirect, which it
  does not follow on a request that carries the API key. The build keeps upstream's third_party folder, so the
  image's licence texts are those of this upstream version. The patch series was ported to this upstream version;
  scripts/prepare-source.py lists it with a digest for each patch.

- 0.1.7-rc.33 adds three optional settings that PaaS and the Podman edition already have; they take effect
  after the add-on restarts. server_name is the name the phone apps and the sign-in page show (empty keeps
  woowtechbot). turns_max_running (1-64) caps the conversation turns that run at the same time (empty keeps
  OpenMausBot's own choice from the host's memory). timezone (an IANA name such as Asia/Taipei) sets the
  server's time zone (empty follows Home Assistant's). A name or turn limit that the installation already
  passes in, as the Podman edition does, still wins, and an invalid value is skipped with a "settings:" line in
  the log instead of stopping the add-on. The settings page now has English translations for every option
  and both ports, and "Enable the model output limit gateway" and "Model service URL" gained descriptions.
  Home Assistant also shows DOCS.md and CHANGELOG.md. It fixes cases where a file the bot attached stayed out
  of the chat until the page was reloaded: rows that arrive while the conversation is being read again, while
  the page reconnects, while a forked conversation opens beside the chat, or before the row they hang from,
  now go back on the branch that the chat shows (patch 0035, which PaaS and Podman are to get as well; the
  server always had the files).
  The same patch fixes a chat that could lose messages after the person sent one while the bot was working:
  the server queues such a message, and what the bot wrote while it was on its way, the message itself and
  every later reply but the newest stayed hidden. Two messages sent in a row no longer hide the conversation
  above them, and the version arrows in a forked conversation beside the chat no longer make the chat itself
  show every version of its messages at once.
  Everything else is as in rc.32.

- 0.1.7-rc.32 is the first release for both CPUs from one repository: the manifest declares amd64 and
  aarch64 and Home Assistant picks ghcr.io/woowtech/{arch}-woowtechbot for the host. The aarch64 image
  (Raspberry Pi 4/5 and other arm64 hosts) has the same add-on layer and the same document and data tool
  layer; a smaller aarch64 Lite image without the tool layer exists as a test tag only. The amd64 tool
  bundle can now be rebuilt from pinned public sources and is checked against the audited manifest; the
  one difference is jieba, which is installed from its hash-locked PyPI source archive instead of a
  locally built wheel. Security: Supervisor credentials (SUPERVISOR_TOKEN, HASSIO_TOKEN,
  SUPERVISOR_SOCKET) no longer reach the upstream server or any command the AI runs; with the default
  API role that token could read only this add-on's own information.

- 0.1.7-rc.31 adds shared rich-file tools: scoped conversation images, tables,
  charts, brand colours and logos in PDF/DOCX/PPTX; bounded multi-scene MP4
  with captions, clip trimming, generic offline narration, supplied narration
  and music; exact existing attachments in ZIP. Document/media previews and
  original Chinese download names are retained. Text edits save a new copy
  without changing the original attachment or starting a model turn.
  Permissions and exact attachment grants are checked again after I/O.
  Production rollout and each deployment variant's acceptance are recorded
  separately; source tests alone are not evidence of a deployed service.

- 0.1.7-rc.30 adds ten-format generation, durable attachment receipts and
  verified downloads, including bounded basic MP4 text cards.

- 0.1.7-rc.29: use woowtech brand blue #6183FC for the shared bubble helmet favicon, PWA icons, iPhone icon and HA store icon/logo. PaaS and Podman use the same artwork. Web and store backgrounds stay transparent; iPhone keeps its white square.

- 0.1.7-rc.28: the HA phone QR encodes the configured public /pair#code link
  accepted by the woowtech scanner. The explicit Open App action keeps the
  legacy invitation, and manual pairing uses the same single-use code.
  See docs/phone-qr-acceptance-20261130.md for candidate and live evidence.

- 0.1.7-rc.27 takes the bubble helmet off its white tile (owner 2026-11-29:
  "favicon圖例都要去用去背的", like the website's avatars): the browser tab,
  About and Settings, the web manifest and the add-on store's icon.png and
  logo.png show the helmet alone on a transparent background, so a dark tab
  strip no longer shows a white square. The iPhone home-screen icon keeps its
  white square, because iOS fills transparent pixels with black. The web
  icons are the Podman edition's files byte for byte again
  (Woow_podman_woowtechbot e2f38936), which PaaS takes as well. Nothing
  outside the front end's icons changes.
- 0.1.7-rc.26 makes the web app's icons the bubble helmet too: the browser
  tab, About and Settings, the web manifest (Android home screen and splash
  screen) and the iPhone home-screen icon, plus the add-on store's icon.png
  and logo.png. The four web icons are the Podman edition's files byte for
  byte (Woow_podman_woowtechbot 22811f15), which PaaS takes as well, so all
  three editions ship the same icons. Their URLs carry the new content hash,
  so browsers and Cloudflare fetch the new artwork. The Home Assistant
  sidebar keeps mdi:robot-happy, as it takes only Material Design Icons.
- 0.1.7-rc.25 replaces the robot with the bubble helmet (owner 2026-11-28,
  decisions 2026-11-29), drawn as the iOS and Android apps draw it, and adds
  458 Traditional Chinese strings the owner approved. Both are shared
  patches written here, 0019 and 0020, which PaaS takes byte for byte and
  Podman gets with this image. Chrome is drawn and named pearl white with a
  silver edge; new bots, a reset and a missing or unknown outline are the
  circle; with no saved expression a bot rests idle. Saved outlines,
  colours, faces and uploaded pictures are kept; old festival bodies show
  the circle without changing saved data.
- 0.1.7-rc.24 names the server woowtechbot (OMB_SERVER_NAME), as PaaS does.
  The sign-in page said "Connect to local-woowtechbot", the container
  hostname, and the phone apps got that name when pairing. A name the
  installation passes in itself, such as the Podman edition's
  WTB_SERVER_NAME, is kept. The app layer is unchanged from rc.23.
- 0.1.7-rc.23 adds the PaaS patch 0018 byte for byte: Android Direct device
  registration for client sessions and a durable relay outbox. It stays off
  until android_push_enabled is set together with this installation's own
  relay credential and HTTPS relay URL.
- 0.1.7-rc.22 aligns 0008 with the PaaS original and adds PaaS patch 0017
  byte for byte after 0008 and 0016.
  The neutral robot now responds to ten general body shapes, ten expressions,
  and black/white facial features. Both production avatar editors hide festival
  choices and automatic festival dressing is disabled. Existing festival body
  IDs render the default robot without changing saved data; uploaded portraits
  keep their existing path. PaaS source: commit
  9bdcbf675d10d82b6dfa6e34f14056e3813de032, patch SHA256
  b63bba9e4771b35ed432f3b6acca40c1ee69af32beb13c82ebbc5ad1b995fbe9.
- 0.1.7-rc.21 versions all web icon URLs using the PaaS artwork hashes,
  including About and Settings, and keeps versioned icons inside HA Ingress.
  The manifest link is versioned too. Artwork remains byte-identical to PaaS.
- 0.1.7-rc.20 adds the PaaS patch 0016 byte for byte: a production build never
  shows upstream's promotions (Teams plan, Grok Bot and MausBot Cloud popups and
  cards, Product Hunt, Boat/ModelGo offers, the GitHub star card, the
  product-updates question, the announcements feed and its page and menu
  entry). They are compiled into the app, so OMB_DISABLE_ANNOUNCEMENTS=1 never
  hid them. The MausBot Cloud settings page and the phone app's name stay.
- 0.1.7-rc.19 takes the PaaS woowtechbot branding byte for byte: patch 0006
  (product and new-install bot name, page titles, web app name, sign-in mail,
  persona) and branding/rebrand.sh, which renames the product in every language
  catalog and replaces the OpenMausBot app icons with the woowtechbot robot.
  The add-on gets icon.png/logo.png from the same artwork and the sidebar uses
  mdi:robot-happy. The MausBot phone app's name, MausBot Cloud/Relay, the
  OpenMausBot links and existing bots' names are unchanged. See docs/branding.md.
- 0.1.7-rc.18 is 0.1.7-rc.14 rebuilt. rc.15–rc.17 bundled the Hermes Agent
  engine; at the owner's request it was removed again and those builds deleted.
- 0.1.7-rc.14 adds the PaaS `document_read` tool (patches 0011–0013): bots can
  read an attachment's PDF text, first XLSX worksheet, or CSV/TSV/TXT/MD/JSON
  text from the message that carried it, without shell access. Readers use the
  existing locked conda tools under prlimit limits and fail closed when missing.
  The final image now overlays this release's OSS `/app` onto the reusable
  tools base so source patches always ship.
- 0.1.7-rc.13 enforces a single `Cache-Control: no-store` response on auth and
  pairing routes at both public and HA Ingress edges, including error responses.
- Optional `published_url` serves static apps through a separate hostname and
  read-only port 8081. Module scripts, relative JSON and browser localStorage can
  use that site's origin while management cookies, storage and APIs remain
  separate. Existing published paths redirect without changing saved site IDs;
  installations without the option retain the existing opaque sandbox mode.
- The published edge never forwards Cookie, Authorization or client forwarding
  headers, exposes no management routes and rejects WebSocket/mutation requests.
  Both management edges reject requests from the published or opaque origin.
  Chromium regressions cover module imports, JSON, editable draft persistence,
  Ingress navigation and management isolation. Image/HA evidence is recorded
  separately from these synthetic-upstream browser tests.

- Excludes the separately licensed enterprise tree before building.
- Changes selected product names to woowtechbot and preserves upstream attribution.
- Adds HA Ingress subpath handling and a Supervisor-peer-only proxy.
- Packages the verified document, OCR, spreadsheet, data and media tools.
- Adds an optional loopback output-limit proxy and restore ownership repair.
- Keeps protocol/storage identifiers and native app compatibility identifiers.
- 0.1.7-rc.2 sets the container browser mode explicitly: Chromium relies on the
  HA container boundary while the app runs as the unprivileged maus user. This
  fixes browser streams closing with 4503 / need=container in rc.1.
- 0.1.7-rc.3 scopes settings/about icons and dynamic touch icons to the HA
  ingress path, including direct DOM-property assignments.
- 0.1.7-rc.4 adds the HA administrator pairing portal, local native-app QR,
  pending-code cancellation/regeneration and one-time first administrator email
  seeding. HA Core validates the browser token on every management request;
  neither ingress visibility nor forwarded identity headers grant access.
- Missing SMTP is explicit and never falls back to upstream account mail. The
  local owner client bounds interrupted/oversized responses and releases locks.
- 0.1.7-rc.5 aligns the source lock, HA manifest and both image version labels.
  Builds and image verification now reject inconsistent versions before release.
  Application and tool contents are unchanged from rc.4.
- 0.1.7-rc.6 adds optional HA relay settings and the company's sign-in mail
  transport contract. It requires HTTPS and a dedicated credential, refuses
  redirects, bounds requests and keeps relay credentials out of bot environments.
  Source preparation now prevents Git ancestor discovery from silently skipping
  the server patch. This does not provision a sender or claim real mail delivery.

- 0.1.7-rc.7 accepts dedicated HA mail credentials (`wtbha1`) while retaining
  the existing PaaS credential contract. Company-side registration, expiry,
  revocation and test-recipient controls are implemented in a separate backend
  candidate; the add-on contains no company SMTP password.
- The unreleased rc.7 Supervisor manifest omits unset optional email/relay
  defaults. An explicit null was rejected by the real Supervisor at startup,
  even though those schema fields are optional. This packaging correction does
  not change the image runtime or require SMTP to use browser pairing.

- 0.1.7-rc.8 adds separate Cloudflare Access Service Auth credentials for the
  company sign-in relay. Successful delivery requires a bounded JSON confirmation;
  redirects, HTML login pages and unconfirmed responses cannot activate an OTP.
  No Cloudflare policy, SMTP account or sender is provisioned by this image.

- 0.1.7-rc.9 adds the self-hosted Published Apps contract already exercised by
  the PaaS edition. A non-root loopback relay persists static apps on `/data`;
  the public and HA Ingress edges expose only `/published/` content, while the
  API token stays in process memory. It also permits safe stored document/text/
  archive attachments while retaining the HTML/executable deny list.
- Published app state changes are serialized and atomically persisted. Blob
  replacement is atomic, obsolete blobs are collected, and corrupted-size
  blobs are requested again. Public files accept GET/HEAD only; active content
  receives a sandbox policy without `allow-same-origin`, so a published page
  cannot inherit the woowtechbot login session or call management APIs.
- rc.9 carries the PaaS production privacy and managed-runtime patches: browser
  analytics are off, self-update checks do not advertise container commands,
  and `@devs` diagnostics are not sent to the upstream Cloud by default. The
  About dialog retains OpenMausBot/Apache-2.0 attribution and default mascot
  placeholders use a neutral robot tile in production.
- The OpenAI-compatible driver now accepts the configured 32k output limit
  directly, including Responses fallback. The existing loopback gateway remains
  available for compatibility with providers that need request normalization.

- 0.1.7-rc.10 adds optional Apporo and woow_prod Odoo MCP settings. Each
  credential-bearing upstream stays in a separate unprivileged gateway process;
  OpenMausBot receives only a loopback URL and an explicit 20-tool read-only
  catalogue. Write tools, unknown methods and non-allowlisted headers are
  rejected before an upstream request is made.
- Managed MCP entries are reconciled after the loopback owner API becomes ready and
  removed when their HA option is cleared. A conflicting user-created entry
  fails closed instead of being silently overwritten. Source tests and direct
  checks against both supplied production endpoints passed; image and installed
  HA acceptance remain release steps.

- 0.1.7-rc.11 fixes the isolated Odoo MCP gateway launcher discovered during
  rc.10 installation acceptance. The gateway deliberately receives no inherited
  `PATH`; it now starts with Node's absolute `process.execPath`, so the
  credential-minimized child remains isolated and can start reliably when Node
  is installed under `/usr/local/bin`. Complete-image verification now starts
  both isolated gateways with synthetic endpoints and no external network, then
  confirms both loopback health checks and managed OpenMausBot entries.

The rc.11 image was published and installed on the original HA service. Both
real Odoo endpoints passed the exact 20-tool catalogue, health and company
reads, local write rejection, Supervisor restart, and cold backup restore. The
application stores loopback URLs only; the upstream addresses remained absent
from application configuration and logs.

On 2026-11-22, the installed rc.11 passed real Claude subscription calls in
both CLI and application flows after Supervisor restart and cold restore.
Public HTTPS phone-protocol tests passed idle heartbeats, disconnected-session
recovery, cursor resume and session revocation. Native phone lifecycle testing
remains pending; the existing Codex login is valid but model calls hit the
account usage limit. GitHub and GHCR remain private pending a distribution
decision. These acceptance tooling and documentation changes do not alter the
rc.11 runtime image.

Further 2026-11-22 acceptance verified actual missed bot-event replay across
the public CF endpoint, and a separate private Supervisor store installation,
rc.10-to-rc.11 update, and cold restore back to rc.10. Temporary resources were
removed; the original rc.11 service and its backups were preserved. A bounded
read-only Codex quota probe confirmed an exhausted weekly window without
starting another model turn. These are acceptance-only changes.
The private rc.11 GHCR image was also downloaded into a fresh OCI layout;
all 30 layers and the config passed descriptor-size and full SHA-256 checks.
This authenticated download does not establish anonymous/public distribution.

- 0.1.7-rc.12 carries the tested manual phone pairing fields and adds
  `Cache-Control: no-store, no-transform` to successful published HTML GET/HEAD
  responses. This asks edge services not to inject script into opaque-origin
  sandbox pages; the sandbox, method restrictions and non-HTML/error cache
  policy remain unchanged. Real CF Web GUI / PaaS Security Access acceptance
  is recorded separately from local HTTP regression and image verification.

The rc.12 image was installed on the original HA add-on after cold backup
00bd8131. Real CF Web GUI 1.1.3 and PaaS Security Access 67 retained their
existing binding and route. Anonymous CF and real HA Ingress returned the
exact published HTML bytes and passed three interactive calculations with no
page exceptions. Installed pairing assets matched source hashes and passed
clipboard, cancellation, redemption, clearing and mobile-width checks. This
does not replace native phone, rc.12 restore or public-distribution acceptance.
