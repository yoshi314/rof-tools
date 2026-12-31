S=$(cd "$(dirname "$0")" && pwd); R=$(dirname "$(dirname "$S")"); L=$(mktemp -d); PROF=$HOME/snap/chromium/common/rofviewtest; m=$1; shift
python3 $R/viewer/rof_view.py "$@" --port 8791 > $L/srv.txt 2>&1 & SP=$!
/snap/bin/chromium --headless=new --user-data-dir=$PROF --remote-debugging-port=9333 --use-angle=swiftshader --enable-unsafe-swiftshader --no-first-run --autoplay-policy=no-user-gesture-required about:blank > $L/chr.txt 2>&1 & CP=$!
cd "$S"; timeout 200 node $S/$m 2>&1 | cut -c1-420; kill $CP; kill $SP; wait; cat $L/srv.txt | tail -5; rm -r "$L" "$PROF"
