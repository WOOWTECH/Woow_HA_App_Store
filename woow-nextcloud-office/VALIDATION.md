# Validation checklist

- `curl http://127.0.0.1:8000/status.php`
- `curl http://127.0.0.1:8000/hosting/discovery`
- `curl http://127.0.0.1:9980/hosting/capabilities`
- port 8000 answers 404 for `/collabora-admin/`, `/browser/dist/admin/admin.html` and a websocket handshake to `/cool/adminws` (no Collabora admin console on the public URL), and for any `cool/0x…` address under `/hosting/`, `/browser/`, `/cool/`
- HA sidebar iframe preserves HA headbar
- browser opens `.docx`, `.xlsx`, `.pptx`, legacy Office files, CSV; PDF opens in Nextcloud PDF viewer
- WebDAV PROPFIND against public URL
