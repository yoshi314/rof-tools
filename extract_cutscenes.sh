#!/bin/sh
# Export all cutscenes as .glb for Blender and the viewer, with relief maps and shine, sound (.wav) and subtitles (.srt) in nine languages.
#
# usage: ./extract_cutscenes.sh [--plain] [--japanese] [--jobs N] [DIR]
#   (nothing)   all 157 scenes, to out/scenes_shine (13 GB)
#   --plain     without relief and shine, to out/scenes (11 GB)
#   --japanese  Japanese instead of English speech, to the folder ja inside the other one, where the viewer looks for it
#   --jobs N    scenes at the same time; each needs up to 2 GB of memory (default: half of the processor's threads, at most 6)
#   DIR         another folder
# 0000.bin must be beside this script. Scenes that are already there are skipped, so you can stop it with Ctrl+C
# (it completes the scenes in progress) and run it again. For a single scene use rof_scene.py, see README.md.
fail() { echo "extract_cutscenes.sh: $1" >&2; exit "${2:-1}"; }
dir= plain= speech=en jobs=
while [ $# -gt 0 ]; do
    case $1 in
        --plain) plain=1 ;;
        --japanese) speech=ja ;;
        --jobs) shift; jobs=${1:-0} ;;
        -h|--help) sed -n '2,/^[^#]/s/^# \{0,1\}//p' "$0"; exit 0 ;;
        -*) fail "unknown option $1" 2 ;;
        *) [ -z "$dir" ] || fail "give only one folder" 2
           case $1 in /*) dir=$1 ;; *) dir=$PWD/$1 ;; esac ;;
    esac
    [ $# -gt 0 ] && shift
done
case $jobs in *[!0-9]*|0) fail "--jobs needs a number from 1" 2 ;; esac
cd "$(dirname "$0")" || exit 1
[ -f 0000.bin ] || fail "0000.bin is not in $PWD"
if [ -z "$dir" ]; then [ -n "$plain" ] && dir=out/scenes || dir=out/scenes_shine; fi
[ "$speech" = ja ] && dir=$dir/ja

set -- --all "$dir" --models 0000.bin --speech "$speech" --subtitles ja en fr de es it ko zh-Hans zh-Hant
[ -n "$plain" ] || set -- "$@" --relief --shine
[ -z "$jobs" ] || set -- "$@" --jobs "$jobs"
exec python3 rof_scene.py "$@"
