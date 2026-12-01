#!/usr/bin/env bash
# ANDROID_JAR, BUILD_TOOLS and KEYSTORE identify SDK platform, tools and signing identity.
set -euo pipefail
: "${ANDROID_JAR:?Set path to android.jar}" "${BUILD_TOOLS:?Set Android SDK build-tools directory}" "${KEYSTORE:?Set signing keystore path}"
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/assets" "$work/classes" "$work/dex"
python3 scripts/package-dashboard.py "$work/assets/dashboard.html" --android --forecast forecast.json
"$BUILD_TOOLS/aapt" package -f -M android/AndroidManifest.xml -I "$ANDROID_JAR" -A "$work/assets" -F "$work/app.apk"
javac -source 8 -target 8 -bootclasspath "$ANDROID_JAR" -d "$work/classes" android/src/pe/rainydays/trujillo/MainActivity.java
jar cf "$work/classes.jar" -C "$work/classes" .
"$BUILD_TOOLS/d8" --lib "$ANDROID_JAR" --min-api 26 --output "$work/dex" "$work/classes.jar"
(cd "$work/dex" && zip -q "$work/app.apk" classes.dex)
"$BUILD_TOOLS/zipalign" -f 4 "$work/app.apk" "$work/aligned.apk"
"$BUILD_TOOLS/apksigner" sign --ks "$KEYSTORE" --out "$work/signed.apk" "$work/aligned.apk"
"$BUILD_TOOLS/apksigner" verify "$work/signed.apk"
cp "$work/signed.apk" web/Rainydays.apk
