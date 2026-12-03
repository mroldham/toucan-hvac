#!/usr/bin/env bash

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$ROOT/.toucan_ocr"

if [ "$(uname -s)" != "Linux" ]; then
    echo "Private OCR installer is intended for Linux."
    exit 0
fi

if [ "$(uname -m)" != "x86_64" ]; then
    echo "Unsupported OCR installation architecture."
    exit 1
fi

. /etc/os-release

if [ "$VERSION_CODENAME" != "bookworm" ]; then
    echo "Unsupported Linux distribution."
    exit 1
fi

WORK=$(mktemp -d)

trap 'rm -rf "$WORK"' EXIT

mkdir -p \
    "$WORK/lists/partial" \
    "$WORK/cache/archives/partial" \
    "$WORK/packages" \
    "$WORK/runtime" \
    "$WORK/apt.conf.d" \
    "$WORK/sources.list.d"

cat > "$WORK/sources.list" <<'APT'
deb https://deb.debian.org/debian bookworm main
deb https://deb.debian.org/debian bookworm-updates main
deb https://deb.debian.org/debian-security bookworm-security main
APT

cat > "$WORK/apt.conf" <<'APT'
Dir::Etc::Parts "-";
Dir::Etc::Main "-";
APT

export APT_CONFIG="$WORK/apt.conf"

APT_OPTIONS=(
    -o "Dir::State::lists=$WORK/lists"
    -o "Dir::Cache=$WORK/cache"
    -o "Dir::Etc::sourcelist=$WORK/sources.list"
    -o "Dir::Etc::sourceparts=$WORK/sources.list.d"
    -o "Debug::NoLocking=true"
)

echo "Installing Toucan private OCR runtime."

apt-get "${APT_OPTIONS[@]}" update

cd "$WORK/packages"

apt-get "${APT_OPTIONS[@]}" download \
    tesseract-ocr \
    tesseract-ocr-eng \
    tesseract-ocr-osd \
    libtesseract5 \
    liblept5

for package in *.deb; do
    dpkg-deb -x "$package" "$WORK/runtime"
done

export LD_LIBRARY_PATH="$WORK/runtime/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"
export TESSDATA_PREFIX="$WORK/runtime/usr/share/tesseract-ocr/5/tessdata"

TESSERACT="$WORK/runtime/usr/bin/tesseract"

"$TESSERACT" --version
"$TESSERACT" --list-langs

mkdir -p "$DEST"

cp -a "$WORK/runtime/." "$DEST/"

mkdir -p "$DEST/bin"

cat > "$DEST/bin/tesseract" <<'WRAPPER'
#!/usr/bin/env bash

set -e

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

export LD_LIBRARY_PATH="$ROOT/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"
export TESSDATA_PREFIX="$ROOT/usr/share/tesseract-ocr/5/tessdata"
export OMP_THREAD_LIMIT=1

exec "$ROOT/usr/bin/tesseract" "$@"
WRAPPER

chmod +x "$DEST/bin/tesseract"

"$DEST/bin/tesseract" --version
"$DEST/bin/tesseract" --list-langs

echo "TOUCAN OCR INSTALLATION SUCCESSFUL"
