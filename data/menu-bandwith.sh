#!/bin/bash
UI_LIB=/usr/local/lib/katsutun/ui.sh
[ -r "$UI_LIB" ] || { echo "KatsuTun Premium UI library is missing. Run: katsu-update apply --force"; exit 1; }
# shellcheck source=data/katsu-ui.sh
. "$UI_LIB"
ui_init
red="$UI_BAD"; green="$UI_GOOD"; yell="$UI_WARN"; tyblue="$UI_ACCENT"
# Legacy palette names used by the screens below now map onto the shared theme.
NC="$UI_RESET"; RED="$UI_BAD"; GREEN="$UI_GOOD"; YELLOW="$UI_WARN"
COLOR1="$UI_ACCENT"; COLBG1="$UI_BAR"; WH="$UI_TEXT"
###########- KatsuTun Premium -##########
clear
ui_title "INFO BANDWITH USAGE"
ui_card_start
echo -e ""
IFACE=$(ip -o -4 route show to default 2>/dev/null | awk '{print $5; exit}')
if [ -n "$IFACE" ]; then
    vnstat -i "$IFACE" 2>/dev/null || vnstat
else
    vnstat
fi
echo -e ""
ui_card_end
echo -e ""
ui_pause
menu-set
