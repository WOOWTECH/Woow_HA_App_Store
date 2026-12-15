if [[ $- == *i* ]]; then
  cat <<'HELP'
OpenDesign CLI terminal (credentials and CLI settings persist in /data/opendesign/home)
  Claude Code login: claude                 then run /login if prompted
  Codex login:       codex login --device-auth
  Pi setup/login:    pi                     then use /login in the TUI
  OpenCode login:    opencode auth login
  Browser BYOK:      OpenDesign Settings > API providers (saved in this browser only)
HELP
fi
