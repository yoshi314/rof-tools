#!/bin/sh
# Extract the models of Zephyr, Leanne and Vashyron and all their clothes.
#
# usage: sh extract_heroes.sh [--normal] [DIR]
#   (nothing)   high resolution, from 0001.bin, to out/high (5 GB)
#   --normal    normal resolution, from 0000.bin, to out/heroes
#   DIR         another folder
# 0000.bin must be beside this script, for high resolution 0001.bin too. Files that are already there are kept,
# so you can stop it and run it again. Names are added if out/names/models.csv exists (rof_tables.py writes it).
entries=100052-100061 dir= normal=   # the last entry has the clothes, the others the models
for a in "$@"; do
    case $a in
        --normal) normal=1 entries=52-61 ;;
        -h|--help) sed -n '2,10s/^# \{0,1\}//p' "$0"; exit 0 ;;
        -*) echo "extract_heroes.sh: unknown option $a" >&2; exit 2 ;;
        *) [ -z "$dir" ] || { echo "extract_heroes.sh: give only one folder" >&2; exit 2; }
           case $a in /*) dir=$a ;; *) dir=$PWD/$a ;; esac ;;
    esac
done
cd "$(dirname "$0")" || exit 1
[ -n "$dir" ] || { [ -n "$normal" ] && dir=$PWD/out/heroes || dir=$PWD/out/high; }
[ -f 0000.bin ] || { echo "extract_heroes.sh: 0000.bin is not in $PWD" >&2; exit 1; }
[ -n "$normal" ] || [ -f 0001.bin ] || { echo "extract_heroes.sh: 0001.bin is not in $PWD; --normal works without it" >&2; exit 1; }

set -- 0000.bin --entries "$entries" --extract "$dir"
[ -f out/names/models.csv ] && set -- "$@" --names out/names/models.csv
exec python3 rof_pack.py "$@"
