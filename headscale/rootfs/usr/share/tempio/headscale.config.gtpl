---
# Woow Headscale VPN add-on — Headscale 設定（由 tempio 從 add-on options 產生）
# 每次 add-on 啟動都會重新 render：手動修改會被覆蓋。
# 基準：WOOWTECH/Woow_vpn_headscale_package（branch podman）config/headscale/config.yaml
# 參考：AlessioBazzanella/homeassistant-headscale-addon、yuriy1337/headscale-ha
# 注意：server_url 的網域不可與 dns.base_domain 相同（cont-init 會驗證）。

# ngrok_enabled 時，services.d/headscale/run 會在啟動前以 tunnel public URL 覆寫此欄位
server_url: "{{ .server_url }}"

listen_addr: 0.0.0.0:8080
metrics_listen_addr: 0.0.0.0:9090
grpc_listen_addr: 0.0.0.0:50443
grpc_allow_insecure: false

noise:
  private_key_path: /var/lib/headscale/noise_private.key

prefixes:
  v4: "{{ .ipv4_prefix }}"
  v6: "{{ .ipv6_prefix }}"
  allocation: sequential

derp:
  # 不自架 DERP relay，使用 Tailscale 公共 DERP map 作為 NAT 穿透 fallback
  server:
    enabled: false
  urls:
    - https://controlplane.tailscale.com/derpmap/default
  paths: []
  auto_update_enabled: true
  update_frequency: 24h

disable_check_updates: true

database:
  type: sqlite
  sqlite:
    path: /var/lib/headscale/db.sqlite
    write_ahead_log: true

# node_expiry / magic_dns / dns_nameservers（0.1.5）：與 PaaS chart、Podman 套件相同的
# 三個設定與值。缺值（例如舊的 options）時用預設：0（永不過期）、true、cloudflare。
# node.expiry 只套用到之後新登入或重新登入的裝置。
node:
  expiry: "{{ if .node_expiry }}{{ .node_expiry }}{{ else }}0{{ end }}"

dns:
  magic_dns: {{ if eq (printf "%v" .magic_dns) "false" }}false{{ else }}true{{ end }}
  base_domain: "{{ .magic_dns_base_domain }}"
  nameservers:
    global:
{{- $nameservers := printf "%v" .dns_nameservers }}
{{- if eq $nameservers "google" }}
      - 8.8.8.8
      - 8.8.4.4
      - 2001:4860:4860::8888
      - 2001:4860:4860::8844
{{- else if eq $nameservers "quad9" }}
      - 9.9.9.9
      - 149.112.112.112
      - 2620:fe::fe
      - 2620:fe::9
{{- else }}
      - 1.1.1.1
      - 1.0.0.1
      - 2606:4700:4700::1111
      - 2606:4700:4700::1001
{{- end }}
    split: {}
  search_domains: []
  # Headplane 直接編輯此檔，Headscale 熱載入，毋須重啟
  extra_records_path: /etc/headscale/dns_records.json

policy:
  mode: file
  # 留空 = 不套用 ACL policy（預設全部放行）。要用 ACL 時把 HuJSON 檔
  # 放進 add-on 設定資料夾（容器內 /etc/headscale），在此填路徑後重啟。
  path: ""

# Headscale CLI 與 server 溝通用的 unix socket（/var/run 為 tmpfs，
# cont-init 每次啟動會重建目錄）
unix_socket: /var/run/headscale/headscale.sock
unix_socket_permission: "0770"

log:
  level: {{ .log_level }}
  format: text

logtail:
  enabled: false
