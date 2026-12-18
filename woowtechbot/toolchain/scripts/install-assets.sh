#!/bin/sh
set -eu
v=/tmp/build/vendor
t=/opt/omb-tools
mkdir -p /opt/omb-bin /opt/omb-fonts /opt/omb-fontconfig /opt/omb-matplotlib "$t/share/tessdata"
for lang in chi_tra chi_tra_vert chi_sim eng; do
  if [ -s "$t/share/tessdata/$lang.traineddata" ]; then cp "$t/share/tessdata/$lang.traineddata" "$t/share/tessdata/${lang}_fast.traineddata"; fi
  cp "$v/tessdata/$lang.traineddata" "$t/share/tessdata/$lang.traineddata"
done
cp "$v/tessdata/osd.traineddata" "$t/share/tessdata/osd.traineddata"
"$t/bin/python" - "$v" <<'PY'
import sys
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
for source, family in [('sans', 'NotoSansTC'), ('serif', 'NotoSerifTC')]:
    for weight, name in [(400, 'Regular'), (700, 'Bold')]:
        font = TTFont(f'{sys.argv[1]}/{source}.ttf')
        font = instantiateVariableFont(font, {'wght': weight}, updateFontNames=True)
        font.save(f'/opt/omb-fonts/{family}-{name}.ttf')
PY
cat > /opt/omb-fontconfig/fonts.conf <<'FC'
<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd"><fontconfig>
<include ignore_missing="yes">/etc/fonts/fonts.conf</include><dir>/opt/omb-fonts</dir>
<alias binding="strong"><family>sans-serif</family><prefer><family>Noto Sans TC</family></prefer></alias>
<alias binding="strong"><family>serif</family><prefer><family>Noto Serif TC</family></prefer></alias>
<alias binding="strong"><family>monospace</family><prefer><family>Noto Sans TC</family></prefer></alias>
<alias binding="same"><family>Microsoft JhengHei</family><accept><family>Noto Sans TC</family></accept></alias>
<alias binding="same"><family>Microsoft JhengHei UI</family><accept><family>Noto Sans TC</family></accept></alias>
<alias binding="same"><family>微軟正黑體</family><accept><family>Noto Sans TC</family></accept></alias>
<alias binding="same"><family>Noto Sans CJK TC</family><accept><family>Noto Sans TC</family></accept></alias>
<alias binding="same"><family>Noto Sans Mono CJK TC</family><accept><family>Noto Sans TC</family></accept></alias>
<alias binding="same"><family>PMingLiU</family><accept><family>Noto Serif TC</family></accept></alias>
<alias binding="same"><family>MingLiU</family><accept><family>Noto Serif TC</family></accept></alias>
<alias binding="same"><family>新細明體</family><accept><family>Noto Serif TC</family></accept></alias>
<alias binding="same"><family>細明體</family><accept><family>Noto Serif TC</family></accept></alias>
<alias binding="same"><family>DFKai-SB</family><accept><family>Noto Serif TC</family></accept></alias>
<alias binding="same"><family>標楷體</family><accept><family>Noto Serif TC</family></accept></alias>
<alias binding="same"><family>BiauKai</family><accept><family>Noto Serif TC</family></accept></alias>
<alias binding="same"><family>Noto Serif CJK TC</family><accept><family>Noto Serif TC</family></accept></alias>
</fontconfig>
FC
printf '%s\n' 'font.family: sans-serif' 'font.sans-serif: Noto Sans TC, DejaVu Sans' 'axes.unicode_minus: False' > /opt/omb-matplotlib/matplotlibrc
lo=$(find /opt/omb-libreoffice/opt -path '*/program/soffice' -type f | head -1)
test -n "$lo" && test -x "$lo"
printf '%s\n' '#!/bin/sh' 'set -eu' "real='$lo'" 'for arg in "$@"; do case "$arg" in -env:UserInstallation=*) exec "$real" "$@";; esac; done' 'p=$(mktemp -d /tmp/lo-profile.XXXXXX)' 'trap '\''rm -rf "$p"'\'' EXIT HUP INT TERM' '"$real" "-env:UserInstallation=file://$p" "$@"' > /opt/omb-bin/soffice
chmod 755 /opt/omb-bin/soffice
ln -s soffice /opt/omb-bin/libreoffice
mkdir -p /etc/profile.d
cat > /etc/profile.d/omb-tools.sh <<'PROFILE'
export PATH="/opt/omb-bin:/opt/omb-tools/bin:/opt/omb-node/node_modules/.bin:$PATH"
export NODE_PATH=/opt/omb-node/node_modules
export MPLCONFIGDIR=/tmp/omb-matplotlib
export MATPLOTLIBRC=/opt/omb-matplotlib/matplotlibrc
export FONTCONFIG_FILE=/opt/omb-fontconfig/fonts.conf
export TESSDATA_PREFIX=/opt/omb-tools/share/tessdata
export POLARS_FORCE_PKG=compat
PROFILE
# Source at the end as well: base images do not all load /etc/profile.d.
printf '\n%s\n' '. /etc/profile.d/omb-tools.sh' >> /etc/profile

install -m 755 /tmp/build/scripts/docx-update-toc /opt/omb-bin/docx-update-toc
install -m 644 /tmp/build/scripts/update-toc.py /opt/omb-bin/update-toc.py
# Login shells may replace PATH. Make the sandbox's tool commands visible in
# the conventional system location, without overwriting commands in the base.
for dir in /opt/omb-tools/bin /opt/omb-node/node_modules/.bin /opt/omb-bin; do
  for cmd in "$dir"/*; do
    [ -f "$cmd" ] && [ -x "$cmd" ] || continue
    name=${cmd##*/}
    [ -e "/usr/local/bin/$name" ] || [ -L "/usr/local/bin/$name" ] || ln -s "$cmd" "/usr/local/bin/$name"
  done
done
