#!/bin/sh
# Export the maps as .glb for Blender, with their own animations, relief maps and shine.
#
# usage: ./extract_maps.sh [--plain] [--jobs N] [DIR [ID...]]
#        ./extract_maps.sh --list
#   (nothing)   all maps, to out/maps_shine (7 GB)
#   --plain     without relief and shine, to out/maps; the files are smaller
#   --jobs N    maps at the same time (default 4); less needs less memory
#   DIR         another folder
#   ID          only these maps, for example: ./extract_maps.sh out/maps_shine 15 83
#   --list      show the ids and names of all maps
# 0000.bin must be beside this script. Maps that are already there are skipped, so you can stop it and run it again.
fail() { echo "extract_maps.sh: $1" >&2; exit "${2:-1}"; }
dir= plain= jobs=4 list= ids=
while [ $# -gt 0 ]; do
    case $1 in
        --plain) plain=1 ;;
        --list) list=1 ;;
        --jobs) shift; jobs=${1:-} ;;
        -h|--help) sed -n '2,/^[^#]/s/^# \{0,1\}//p' "$0"; exit 0 ;;
        -*) fail "unknown option $1" 2 ;;
        *) if [ -n "$dir" ]; then ids="$ids $1"; else case $1 in /*) dir=$1 ;; *) dir=$PWD/$1 ;; esac; fi ;;
    esac
    [ $# -gt 0 ] && shift
done
case $jobs in ''|*[!0-9]*|0) fail "--jobs needs a number from 1" 2 ;; esac
cd "$(dirname "$0")" || exit 1
[ -f 0000.bin ] || fail "0000.bin is not in $PWD"
if [ ! -f out/names/models.csv ]; then           # the names of people, enemies and maps
    echo "Writing the names to out/names..."
    python3 rof_tables.py 0000.bin out/names > /dev/null || echo "No names: out/names is there, but without models.csv" >&2
fi

if [ -n "$list" ]; then
    set -- 0000.bin --list
else
    if [ -z "$dir" ]; then [ -n "$plain" ] && dir=out/maps || dir=out/maps_shine; fi
    set -- 0000.bin "$dir" $ids --jobs "$jobs"         # no quotes: one word for each id
    [ -n "$plain" ] || set -- "$@" --relief --shine
fi
[ -f out/names/models.csv ] && set -- "$@" --names out/names/models.csv
exec python3 rof_map.py "$@"
