#!/bin/sh
# Write all text of the game (dialogue, menus, names, credits) as one table for each language, for a spreadsheet.
#
# usage: ./extract_text.sh [DIR [LANGUAGE...]]
#   (nothing)   all languages, to out/text: en.csv, ja.csv... (22 MB)
#   DIR         another folder
#   LANGUAGE    only these: ja en fr de es it ko zh-Hans zh-Hant, for example: ./extract_text.sh out/text_en en
# other.csv has the text whose language is not clear. 0000.bin must be beside this script. Existing tables are never overwritten.
fail() { echo "extract_text.sh: $1" >&2; exit "${2:-1}"; }
case ${1:-} in
    -h|--help) sed -n '2,/^[^#]/s/^# \{0,1\}//p' "$0"; exit 0 ;;
    -*) fail "unknown option $1" 2 ;;
esac
case ${1:-} in '') dir=out/text ;; /*) dir=$1 ;; *) dir=$PWD/$1 ;; esac
[ $# -gt 0 ] && shift
cd "$(dirname "$0")" || exit 1
[ -f 0000.bin ] || fail "0000.bin is not in $PWD"

[ $# -gt 0 ] && set -- --lang "$@"
exec python3 rof_text.py --archive 0000.bin --all "$dir" "$@"
