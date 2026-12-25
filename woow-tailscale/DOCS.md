> **WoowTech fork provenance:** This is an MIT-licensed fork of [`hassio-addons/app-tailscale`](https://github.com/hassio-addons/app-tailscale) at upstream commit `24464c97a779bdd64c9975f514bff6e1d9058cca`. Woow retains the upstream add-on baseline and is prepared for managed control-server migration.

# Home Assistant Community App: Tailscale

Tailscale is a zero config VPN, which installs on any device in minutes,
including your Home Assistant instance.

Create a secure network between your servers, computers, and cloud instances.
Even when separated by firewalls or subnets, Tailscale just works. Tailscale
manages firewall rules for you, and works from anywhere you are.

## Prerequisites

This add-on supports both Tailscale's official control plane and
Headscale-compatible control planes.

To use Tailscale's official control plane, you need a Tailscale account. It is
free to use for personal and hobby projects up to 100 clients/devices on a
single user account; sign up with Google, Microsoft, or GitHub at:

<https://login.tailscale.com/start>

For Headscale, use the account or user configured by your Headscale
administrator. A Tailscale account is not required for Headscale.

## Installation

1. Click the Home Assistant My button below to open the app on your Home
   Assistant instance.

   [![Open this app in your Home Assistant instance.][app-badge]][app]

1. Click the "Install" button to install the app.
1. Start the "Tailscale" app.
1. Check the logs of the "Tailscale" app to see if everything went well.
1. When using Tailscale's official control plane, open the Web UI of the
   "Tailscale" app to complete authentication and couple your Home Assistant
   instance with your Tailscale account. **Note:** Some browsers don't work
   with this step. It is recommended to complete this step on a desktop or
   laptop computer using the Chrome browser.

   For Headscale, use the [GUI pairing steps](#pair-with-woow-headscale-in-home-assistant).
1. Check the logs of the "Tailscale" app again, to see if everything went
   well.
1. Done!

## Configuration

The app by default exposes "Exit Node" capabilities that you can enable from
your Tailscale account. Additionally, if the Supervisor managed your network
(which is the default), the app will also advertise routes to your subnets on
all supported interfaces to Tailscale.

Consider disabling key expiry to avoid losing connection to your Home Assistant
device. See [Key expiry][tailscale_info_key_expiry] for more information.

Logging in to Tailscale, you can configure your Tailscale network right from
their interface.

<https://login.tailscale.com/>

1. Navigate to the [Machines page][tailscale_machines] of the admin console, and
   find your Home Assistant instance.

1. Click on the **&hellip;** icon at the right side and select the "Edit route
   settings..." option. The "Exit node" and "Subnet routes" functions can be
   enabled here.

1. Click on the **&hellip;** icon at the right side and select the "Disable key
   expiry" option.

```yaml
accept_dns: true
accept_routes: true
advertise_exit_node: true
advertise_connector: true
advertise_routes:
  - local_subnets
  - 192.168.1.0/24
  - fd12:3456:abcd::/64
always_use_derp: false
exit_node: 100.101.102.103
hostname: ""
log_level: info
login_server: "https://controlplane.tailscale.com"
auth_key: ""
no_logs: true
share_homeassistant: disabled
share_on_port: 443
snat_subnet_routes: true
stateful_filtering: false
tags:
  - tag:example
  - tag:homeassistant
taildrive:
  addons: false
  addon_configs: false
  backup: false
  config: false
  media: false
  share: false
  ssl: false
taildrop: true
userspace_networking: true
```

## Pair with Woow Headscale in Home Assistant

1. Open **Woow Headscale VPN → Web UI** in Home Assistant. In Headplane,
   create the intended owner on **Users** if needed. Go to **Settings → Manage
   Auth Keys → Create pre-auth key**, select that owner in the **User** field,
   leave **Reusable** off, and copy the key shown after creation. This is a
   device enrollment key, not a Headscale administrator API key.
2. Open **Woow Tailscale → Configuration**. Set `login_server` to the
   Headscale **control URL** that this HA device can reach, for example your
   public HTTPS/ngrok URL or `http://<HA_IP>:28080` on the same LAN. Paste the
   copied key into **One-time pairing key** (`auth_key`). Save and start or
   restart the add-on.
3. Open **Woow Tailscale → Web UI** to see its connected state and Tailscale
   address. In Headplane **Machines**, confirm the node appears under the
   selected user. Test access to a peer from this Home Assistant node.

The Headplane Web UI is accessed through **Home Assistant Ingress**. Its URL is
different from `login_server`; do not paste the Ingress URL as the control
server. Once the node is running, the add-on clears `auth_key` from the HA
options. Its local Tailscale identity persists across restarts.
For Headscale, assign ACL tags to the pre-auth key in Headplane, not the
Tailscale add-on's `tags` field. Headscale 0.29 rejects client-requested tags
during pre-auth key registration; the add-on omits that flag for custom control
servers.

If you prefer the interactive registration flow, leave `auth_key` empty. Start
the add-on, copy the `/register/hskey-authreq-...` address from its log, then
approve the device in Headplane **Add Device** under the desired owner. The
Tailscale Web UI remains a read-only status view; pairing options are in the
Home Assistant Configuration page.

If a key is invalid, expired, or already used, create another one-use key for
the correct owner, replace `auth_key`, save, and restart. The option remains
available until the node connects. When this add-on is already connected, a
new key is ignored and cleared so the existing node is not reauthenticated.
If the node itself expires or is removed, create a new key and restart with the
**same** `login_server`; the existing local state is retained. Changing
`login_server` to another control plane is a separate migration that backs up
and replaces local identity; see below.

## Control server / Headscale migration

To migrate from the official Home Assistant Tailscale add-on to Woow Tailscale:

1. Stop `a0d7b954_tailscale`. Do not operate both add-ons at once.
2. Install **Woow Tailscale** and open its Configuration page
   (`/config/app/1b7b4ce7_woow-tailscale/config`).
3. Copy your desired routing and DNS settings, then set `login_server` to the
   Headscale control URL that this device can reach. For example:

   ```yaml
   login_server: "https://loving-woodcock-cleanly.ngrok-free.app"
   ```

4. Follow the [GUI pairing steps](#pair-with-woow-headscale-in-home-assistant),
   or use the interactive registration URL from the add-on log.
5. Verify the log shows `active login: <user>` and a `100.x.x.x` peer API
   address.

> [!WARNING]
> Changing `login_server` backs up and removes the local Tailscale identity.
> The new identity requires approval and can leave the previous node offline;
> a Headscale administrator should remove that old node when appropriate.

### Recovery

`/data/state-backups/` contains emergency backups of state removed during a
control-server change. These archives contain private-key-bearing state: stop
the add-on and contact or consult support before attempting a restore. Do not
blindly restore an archive. The add-on retains only the three latest archives.

> [!NOTE]
> Some of the configuration options are also available on Tailscale's web
> interface through the Web UI, but they are made read only there. You can't
> change them through the Web UI, because all the changes made there would be
> lost when the app is restarted.

### Option: `accept_dns`

This option allows you to accept the DNS settings of your tailnet that are
configured on the [DNS page][tailscale_dns] of the admin console. When disabled,
Tailscale's DNS resolves only tailnet addresses, no global nameservers from the
admin console are applied.

For more information, see the "DNS" section of this documentation.

This option is enabled by default.

### Option: `accept_routes`

This option allows you to accept subnet routes advertised by other nodes in
your tailnet.

More information: [Subnet routers][tailscale_info_subnets]

This option is enabled by default.

### Option: `advertise_exit_node`

This option allows you to advertise this Tailscale instance as an exit node.

By setting a device on your network as an exit node, you can use it to
route all your public internet traffic as needed, like a consumer VPN.

More information: [Exit nodes][tailscale_info_exit_nodes]

This option is enabled by default.

**Note:** You can't advertise this device as an exit node and at the same time
specify an exit node to use. See also the "Option: `exit_node`" section of this
documentation.

### Option: `advertise_connector`

This option allows you to advertise this Tailscale instance as an app connector.

When you use an app connector, you specify which applications you wish to make
accessible over your tailnet, and the domains for those applications. Any traffic
for that application is then forced over the tailnet to a node running an app
connector before egressing to the target domains. This is useful for cases where
the application has an allowlist of IP addresses which can connect to it: the IP
address of the node running the app connector can be added to the allowlist, and
all nodes on the tailnet will use that IP address for their traffic egress.

More information: [App connectors][tailscale_info_app_connectors]

This option is enabled by default.

### Option: `advertise_routes`

This option allows you to advertise routes to subnets (accessible on the network
your device is connected to) to other clients on your tailnet.

By adding to the list the IP addresses and masks of the subnet routes, you can
use it to make your devices on these subnets accessible within your tailnet.

If you want to disable this option, specify an empty list in the configuration
(`[]` in YAML).

More information: [Subnet routers][tailscale_info_subnets]

The app by default will advertise routes to your subnets on all supported
interfaces by adding `local_subnets` to the list.

### Option: `always_use_derp`

When enabled forces all peer communication over DERP by disabling the use of
UDP.

This option is disabled by default.

Basically you will never want to enable this option. Try to enable it only, when
you experience that connections to your Home Assistant device regularly freeze
(even when you can ping the device, the web page or the Home Assistant app is
unresponsive), and you have to reload the web page or force stop the Home
Assistant app to make them work again. The root cause can be that your ISP
erroneously drops UDP packets on certain conditions.

### Option: `exit_node`

This option allows you to specify another Tailscale instance as an exit node for
this device.

By setting a device on your network as an exit node, you can use it to
route all your public internet traffic as needed, like a consumer VPN.

More information: [Exit nodes][tailscale_info_exit_nodes]

This option is unused by default. To make it visible on the configuration
editor, click "Show unused optional configuration options" at the bottom of the
page.

**Note:** You can't advertise this device as an exit node and at the same time
specify an exit node to use. See also the "Option: `advertise_exit_node`"
section of this documentation.

**Note:** The `exit-node-allow-lan-access` option is always enabled when an exit
node is specified. This is required by the Home Assistant environment.

### Option: `hostname`

節點名稱（選填，0.1.8 起）：tailnet 上顯示的名稱，只能用英文字母、數字與連字號，
最多 63 個字元。留空時用 Home Assistant 的主機名稱，和之前的版本相同。重新啟動
app 後生效；tailnet 上的 MagicDNS 名稱與 Serve／Funnel 的分享網址可能跟著改成新
名稱。

The name this node uses on the tailnet (letters, digits and hyphens, up to 63
characters). Leave it empty to keep using the Home Assistant host name, as
earlier versions did. It takes effect when the app restarts; the node's
MagicDNS name and the Serve or Funnel URL may change with it.

### Option: `log_level`

Optionally enable tailscaled debug messages in the app's log. Turn it on only
in case you are troubleshooting, because Tailscale's daemon is quite chatty.
Since 0.1.8 the log level no longer decides whether tailscaled uploads its
logs to log.tailscale.io; the `no_logs` option does.

The `log_level` option controls the level of log output by the app and can
be changed to be more or less verbose, which might be useful when you are
dealing with an unknown issue. Possible values are:

- `trace`: Since 0.1.9 the same as `debug` for the app's own startup scripts
  (their `trace` lines printed the app's options, including `auth_key`);
  tailscaled logs in full, as with `debug`.
- `debug`: Shows detailed debug information.
- `info`: Normal (usually) interesting events.
- `notice`: Normal but significant events.
- `warning`: Exceptional occurrences that are not errors.
- `error`: Runtime errors that do not require immediate action.
- `fatal`: Something went terribly wrong. App becomes unusable.

Please note that each level automatically includes log messages from a
more severe level, e.g., `debug` also shows `info` messages. By default,
the `log_level` is set to `info`, which is the recommended setting unless
you are troubleshooting.

### Option: `login_server`

This option lets you to specify a custom control server instead of the default
(`https://controlplane.tailscale.com`). This is useful if you are running your
own Tailscale control server, for example, a self-hosted [Headscale] instance.

### Option: `auth_key`

An optional one-use Headscale pre-auth key for enrolling this device under the
owner selected in Headplane. The field is masked. The key is passed to
Tailscale through a temporary file, then cleared from the HA add-on options
after a confirmed connection. A failed enrollment keeps the option for retry.
Leave it empty to use the registration URL flow. Never enter a Headscale
administrator API key here.

Up to 0.1.8, `log_level: trace` printed the add-on's raw options, this key
included, into the add-on log. Since 0.1.9 the startup scripts log at `debug`
at most, so no `log_level` writes the key. If you used `trace` while this field
held a key before 0.1.9, expire that key in Headplane (or the control server
you use) and create a new one; updating does not remove old lines from the
Home Assistant host's log.

### Option: `no_logs`

不上傳診斷記錄到 Tailscale（0.1.8 起，預設開啟）：開啟時 tailscaled 以
`--no-logs-no-support` 執行，不把診斷記錄上傳到 Tailscale 公司；關閉才能向
Tailscale 官方申請支援。0.1.7 以前由記錄等級決定（只有 `debug`、`trace` 時上傳），
現在只看這個開關。

When enabled (the default), tailscaled runs with `--no-logs-no-support` and does
not upload its diagnostic logs to Tailscale Inc. Turn it off only when you need
support from Tailscale. Up to 0.1.7 the upload followed `log_level` (it happened
only at `debug` and `trace`); now only this option decides.

### Option: `share_homeassistant`

This option allows you to enable Tailscale Serve or Funnel features to present
your Home Assistant instance with a valid certificate on your tailnet or on the
internet.

This option is disabled by default.

Tailscale can provide a TLS certificate for your Home Assistant instance within
your tailnet domain.

This can prevent browsers from warning that HTTP URLs to your Home Assistant
instance look unencrypted (browsers are not aware that the connections between
Tailscale nodes are secured with end-to-end encryption).

With the Tailscale Serve feature, you can access your Home Assistant instance
with the provided certificate within your tailnet from devices already connected
to your tailnet.

With the Tailscale Funnel feature, you can access your Home Assistant instance
with the provided certificate not only within your tailnet but even from the
wider internet using your Tailscale domain (like
`https://homeassistant.tail1234.ts.net`) from devices **without installed
Tailscale VPN client** (for example, on general phones, tablets, and laptops).

**Client** &#8658; _Internet_ &#8658; **Tailscale Funnel** (TCP proxy) &#8658;
_VPN_ &#8658; **Tailscale Serve** (HTTPS proxy) &#8594; **HA** (HTTP web-server)

More information: [Enabling HTTPS][tailscale_info_https],
[Tailscale Serve][tailscale_info_serve], [Tailscale Funnel][tailscale_info_funnel].

1. Configure Home Assistant to be accessible through an HTTP connection (this is
   the default). See [HTTP integration documentation][http_integration] for more
   information. If you still want to use another HTTPS connection to access Home
   Assistant, please use a reverse proxy app.

1. Home Assistant, by default, blocks requests from reverse proxies, like the
   Tailscale Serve. To enable it, add the following lines to your
   `configuration.yaml`, without changing anything (don't forget to restart Home
   Assistant after the changes are saved):

   ```yaml
   http:
     use_x_forwarded_for: true
     trusted_proxies:
       - 127.0.0.1
   ```

1. Navigate to the [DNS page][tailscale_dns] of the admin console:
   - Choose a tailnet name.

   - Enable MagicDNS if not already enabled.

   - Under HTTPS Certificates section, click Enable HTTPS.

1. Optionally, if you want to use Tailscale Funnel, navigate to the [Access
   controls page][tailscale_acls] of the admin console:
   - Add the required `funnel` node attribute to the tailnet policy file. See
     [Tailnet policy file requirement][tailscale_info_funnel_policy_requirement]
     for more information.

1. Restart the app.

**Note**: After initial setup, it can take up to 10 minutes for the domain to
be publicly available.

**Note:** You should not use the port number in the URL that you used
previously to access Home Assistant. Tailscale Serve and Funnel works on the
default HTTPS port 443 (or the port configured in option `share_on_port`).

**Note:** If you encounter strange browser behaviour or strange error messages,
try to clear all site-related cookies, clear all browser cache, and restart the
browser.

### Option: `share_on_port`

This option lets you specify which port the Tailscale Serve and Funnel features
will use to present your Home Assistant instance on the tailnet and on the
internet.

Only ports 443, 8443, and 10000 are allowed by Tailscale.

Port 443 is used by default.

### Option: `snat_subnet_routes`

This option allows subnet devices to see the traffic originating from the subnet
router, and this simplifies routing configuration.

This option is enabled by default.

To support advanced [Site-to-site networking][tailscale_info_site_to_site] (e.g.
to traverse multiple networks), you can disable this functionality, and follow
steps in the [Site-to-site networking][tailscale_info_site_to_site] guide (Note:
The app already handles "IP address forwarding" and "Clamp the MSS to the
MTU" for you).

**Note:** Only disable this option if you fully understand the implications.
Keep it enabled if preserving the real source IP address is not critical for
your use case.

### Option: `stateful_filtering`

This option enables stateful packet filtering on packet-forwarding nodes (exit
nodes, subnet routers, and app connectors), to only allow return packets for
existing outbound connections. Inbound packets that don't belong to an existing
connection are dropped.

This option is disabled by default.

### Option: `tags`

This option allows you to specify specific tags for this Tailscale instance.
They need to start with `tag:`.

More information: [Tags][tailscale_info_tags]

### Option: `taildrive`

This option allows you to specify which Home Assistant directories you want to
share with other Tailscale nodes using Taildrive.

Only the listed directories are available.

These options are disabled by default.

More information: [Taildrive][tailscale_info_taildrive]

### Option: `taildrop`

This app supports [Tailscale's Taildrop][tailscale_info_taildrop] feature,
which allows you to send files to your Home Assistant instance from other
Tailscale devices.

This option is enabled by default.

Received files are stored in the `/share/taildrop` directory.

### Option: `userspace_networking`

The app uses [userspace networking mode][tailscale_info_userspace_networking]
to make your Home Assistant instance (and optionally the local subnets)
accessible within your tailnet.

This option is enabled by default.

If you need to access other clients on your tailnet from your Home Assistant
instance, disable userspace networking mode, which will create a `tailscale0`
network interface on your host.

To be able to address other clients on your tailnet not only by their tailnet IP
but also by their tailnet name, see the "DNS" section of this documentation.

If you want to access other clients on your tailnet even from your local subnet,
follow steps in the [Site-to-site networking][tailscale_info_site_to_site] guide
(Note: The app already handles "IP address forwarding" and "Clamp the MSS to
the MTU" for you).

**Note:** In case your local subnets collide with subnet routes within your
tailnet, your local network access has priority, and these addresses won't be
routed toward your tailnet. This will prevent your Home Assistant instance from
losing network connection. This also means that using the same subnet on
multiple nodes for load balancing and failover is impossible with the current
app behavior.

**Note:** The `userspace_networking` option can remain enabled if you only need
one-way access from tailnet clients to your local subnet, without requiring
access from your local subnet to other tailnet clients.

**Note:** If you implement Site-to-site networking, but you are not interested
in the real source IP address, i.e. subnet devices can see the traffic
originating from the subnet router, you don't need to disable the
`snat_subnet_routes` option, this can simplify routing configuration.

## Network

### Port: `41641/udp`

UDP port to listen on for WireGuard and peer-to-peer traffic.

Use this option (and router port forwarding) if you experience that Tailscale
can't establish peer-to-peer connections to some of your devices (usually behind
CGNAT networks). You can test connections with `tailscale ping
<hostname-or-ip>`.

When not set, an automatically selected port is used by default.

## DNS

When the `userspace_networking` option is disabled, Tailscale provides a DNS (at
100.100.100.100 and fd7a:115c:a1e0::53) to be able to address other clients on
your tailnet not only by their tailnet IP but also by their tailnet name.

More information: [What is 100.100.100.100][tailscale_info_quad100],
[DNS in Tailscale][tailscale_info_dns], [MagicDNS][tailscale_info_magicdns],
[Access a Pi-hole from anywhere][tailscale_info_pi_hole].

1. Check that the `userspace_networking` option is disabled.

1. Check that under **Settings** -> **System** -> **Network** Tailscale's DNS is
   **_not_** configured as a DNS server.

1. In the command line, execute `ha dns options --servers dns://100.100.100.100`.

   **Note:** _This command replaces the existing DNS server list in Home
   Assistant and restarts the internal DNS server. To specify an empty DNS list
   (i.e. to remove `dns://100.100.100.100` from the list), you must use
   `ha dns reset` and `ha dns restart` commands both. This server list is
   additional and queried before the DNS servers specified in Network settings
   above. This configuration is persistent, you have to execute it only once._

**Note:** The only difference compared to the general Tailscale experience, is
that you always have to use the fully qualified domain name instead of only the
device name, i.e. `ping some-tailnet-device.tail1234.ts.net` works, but `ping
some-tailnet-device` does not work.

**Note:** If you are running your own DNS (like AdGuard) **_on this_** Home
Assistant device also, and this device is configured as global nameserver on the
[DNS page][tailscale_dns] of the admin console, then:

1. Disable the `accept_dns` option to prevent the Tailscale DNS from redirecting
   queries from your device back to itself, which would cause a loop.

1. Configure your own DNS for Home Assistant (instead of 100.100.100.100), and
   in your own DNS configure Tailscale DNS for your tailnet domain as upstream
   DNS server (e.g. in case of AdGuard `[/tail1234.ts.net/]100.100.100.100`).

## Changelog & Releases

This repository keeps a change log using [GitHub's releases][releases]
functionality.

Releases are based on [Semantic Versioning][semver], and use the format
of `MAJOR.MINOR.PATCH`. In a nutshell, the version will be incremented
based on the following:

- `MAJOR`: Incompatible or major changes.
- `MINOR`: Backwards-compatible new features and enhancements.
- `PATCH`: Backwards-compatible bugfixes and package updates.

## Support

Got questions?

For support or feature requests, [open an issue][issue] in the WoowTech HA
App Store repository.

## Authors & contributors

The original setup of this repository is by [Franck Nijhof][frenck].

For a full list of all authors and contributors,
check [the contributor's page][contributors].

## License

MIT License

Copyright (c) 2021-2026 Franck Nijhof

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

[app-badge]: https://my.home-assistant.io/badges/supervisor_addon.svg
[app]: https://my.home-assistant.io/redirect/supervisor_addon/?addon=woow-tailscale&repository_url=https%3A%2F%2Fgithub.com%2FWOOWTECH%2FWoow_HA_App_Store
[contributors]: https://github.com/hassio-addons/app-tailscale/graphs/contributors
[frenck]: https://github.com/frenck
[headscale]: https://github.com/juanfont/headscale
[http_integration]: https://www.home-assistant.io/integrations/http/
[issue]: https://github.com/WOOWTECH/Woow_HA_App_Store/issues
[releases]: https://github.com/WOOWTECH/Woow_HA_App_Store/releases
[semver]: https://semver.org/spec/v2.0.0.html
[tailscale_acls]: https://login.tailscale.com/admin/acls
[tailscale_dns]: https://login.tailscale.com/admin/dns
[tailscale_info_app_connectors]: https://tailscale.com/docs/features/app-connectors
[tailscale_info_dns]: https://tailscale.com/docs/reference/dns-in-tailscale
[tailscale_info_exit_nodes]: https://tailscale.com/docs/features/exit-nodes
[tailscale_info_funnel]: https://tailscale.com/docs/features/tailscale-funnel
[tailscale_info_funnel_policy_requirement]: https://tailscale.com/docs/features/tailscale-funnel#requirements-and-limitations
[tailscale_info_https]: https://tailscale.com/docs/how-to/set-up-https-certificates
[tailscale_info_key_expiry]: https://tailscale.com/docs/features/access-control/key-expiry
[tailscale_info_magicdns]: https://tailscale.com/docs/features/magicdns
[tailscale_info_pi_hole]: https://tailscale.com/docs/solutions/block-ads-all-devices-anywhere-using-raspberry-pi
[tailscale_info_quad100]: https://tailscale.com/docs/reference/quad100
[tailscale_info_serve]: https://tailscale.com/docs/features/tailscale-serve
[tailscale_info_site_to_site]: https://tailscale.com/docs/features/site-to-site
[tailscale_info_subnets]: https://tailscale.com/docs/features/subnet-routers
[tailscale_info_tags]: https://tailscale.com/docs/features/tags
[tailscale_info_taildrive]: https://tailscale.com/docs/features/taildrive
[tailscale_info_taildrop]: https://tailscale.com/docs/features/taildrop
[tailscale_info_userspace_networking]: https://tailscale.com/docs/concepts/userspace-networking
[tailscale_machines]: https://login.tailscale.com/admin/machines
