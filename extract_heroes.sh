#!/bin/sh
# Extract the models of Zephyr, Leanne and Vashyron and all their clothes, for the viewer and rof_faa.py.
#
# usage: ./extract_heroes.sh [--normal] [DIR]
#   (nothing)   high resolution, from 0001.bin, to out/high (5 GB)
#   --normal    normal resolution, from 0000.bin, to out/heroes (340 MB)
#   DIR         another folder
# 0000.bin must be beside this script, for high resolution 0001.bin too. Files that are already there are kept,
# so you can stop it and run it again.
fail() { echo "extract_heroes.sh: $1" >&2; exit "${2:-1}"; }
entries=100052-100061 dir= normal=   # the last entry has the clothes, the others the models
for a in "$@"; do
    case $a in
        --normal) normal=1 entries=52-61 ;;
        -h|--help) sed -n '2,/^[^#]/s/^# \{0,1\}//p' "$0"; exit 0 ;;
        -*) fail "unknown option $a" 2 ;;
        *) [ -z "$dir" ] || fail "give only one folder" 2
           case $a in /*) dir=$a ;; *) dir=$PWD/$a ;; esac ;;
    esac
done
cd "$(dirname "$0")" || exit 1
[ -f 0000.bin ] || fail "0000.bin is not in $PWD"
[ -n "$normal" ] || [ -f 0001.bin ] || fail "0001.bin is not in $PWD; --normal works without it"
if [ -z "$dir" ]; then [ -n "$normal" ] && dir=out/heroes || dir=out/high; fi
if [ ! -f out/names/models.csv ]; then           # the names of people, enemies and maps
    echo "Writing the names to out/names..."
    python3 rof_tables.py 0000.bin out/names > /dev/null || echo "No names: out/names is there, but without models.csv" >&2
fi

set -- 0000.bin --entries "$entries" --extract "$dir"
[ -f out/names/models.csv ] && set -- "$@" --names out/names/models.csv
python3 rof_pack.py "$@" || exit
all=; [ -f out/all/files.csv ] && [ -z "$normal" ] && all='out/all '
scenes=; [ -d out/scenes_shine ] && scenes=' --scenes out/scenes_shine'
echo "To see them: python3 viewer/rof_view.py $all'$dir'$scenes"
[ -n "$normal" ] || echo 'Then tick "high-resolution versions" above the list of models.'
