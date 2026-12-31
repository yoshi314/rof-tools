#!/bin/sh
# Extract all files of the game, unpacked, with a list of them (files.csv) that has the names of people, enemies and maps.
#
# usage: ./extract_all.sh [--high] [DIR]
#   (nothing)   everything in normal resolution, from 0000.bin, to out/all (21 GB)
#   --high      also the high-resolution versions, from 0001.bin (110 GB more)
#   DIR         another folder
# 0000.bin must be beside this script, for --high 0001.bin too. Files that are already there are kept,
# so you can stop it and run it again. The files are the game's own formats; README.md says which script converts which.
fail() { echo "extract_all.sh: $1" >&2; exit "${2:-1}"; }
dir= high=
for a in "$@"; do
    case $a in
        --high) high=1 ;;
        -h|--help) sed -n '2,/^[^#]/s/^# \{0,1\}//p' "$0"; exit 0 ;;
        -*) fail "unknown option $a" 2 ;;
        *) [ -z "$dir" ] || fail "give only one folder" 2
           case $a in /*) dir=$a ;; *) dir=$PWD/$a ;; esac ;;
    esac
done
cd "$(dirname "$0")" || exit 1
[ -f 0000.bin ] || fail "0000.bin is not in $PWD"
[ -z "$high" ] || [ -f 0001.bin ] || fail "0001.bin is not in $PWD; without --high it is not needed"
[ -n "$dir" ] || dir=out/all
if [ ! -f out/names/models.csv ]; then           # the names of people, enemies and maps
    echo "Writing the names to out/names..."
    python3 rof_tables.py 0000.bin out/names > /dev/null || echo "No names: out/names is there, but without models.csv" >&2
fi

set -- 0000.bin --extract "$dir"
[ -n "$high" ] || set -- "$@" --normal-only
[ -f out/names/models.csv ] && set -- "$@" --names out/names/models.csv
python3 rof_pack.py "$@" || exit
echo "To see them: python3 viewer/rof_view.py '$dir'"
