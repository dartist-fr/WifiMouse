#!/usr/bin/env bash
# Compile l'APK WiFiMouse sans Gradle (aapt2 + javac + d8 + apksigner).
# Utile là où Gradle ne peut pas tourner ; sinon, assembleDebug fait la même chose.
# Variables attendues : JAVA_HOME (JDK 17), ANDROID_SDK (platforms/android-34
# et build-tools/34.0.0). Sortie : app/build/outputs/apk/debug/app-debug.apk
set -euo pipefail
cd "$(dirname "$0")"
: "${JAVA_HOME:?JAVA_HOME manquant (JDK 17)}"
: "${ANDROID_SDK:?ANDROID_SDK manquant}"
export PATH="$JAVA_HOME/bin:$PATH"  # d8 et apksigner lancent java via le PATH
BT="$ANDROID_SDK/build-tools/34.0.0"
ANDROID_JAR="$ANDROID_SDK/platforms/android-34/android.jar"
OUT="app/build/outputs/apk/debug"
WORK="app/build/manual"
rm -rf "$WORK"
mkdir -p "$WORK/res" "$WORK/gen" "$WORK/classes" "$OUT"

# Icône : copiée depuis la racine du repo (même logo que la PWA)
mkdir -p app/src/main/res/mipmap-xxxhdpi
cp ../web/icon-512.png app/src/main/res/mipmap-xxxhdpi/ic_launcher.png
cp ../web/icon-512.png app/src/main/res/mipmap-xxxhdpi/ic_launcher_round.png
"$BT/aapt2" compile --dir app/src/main/res -o "$WORK/res.zip"
# aapt2 seul exige l'attribut package (Gradle l'injecte via namespace)
sed 's|<manifest |<manifest package="fr.dartist.wifimouse" android:versionCode="20" android:versionName="0.4.15" |' \
  app/src/main/AndroidManifest.xml > "$WORK/AndroidManifest.xml"
"$BT/aapt2" link -o "$WORK/unsigned.apk" -I "$ANDROID_JAR" \
  --manifest "$WORK/AndroidManifest.xml" \
  --min-sdk-version 26 --target-sdk-version 34 \
  --java "$WORK/gen" "$WORK/res.zip"

"$JAVA_HOME/bin/javac" -encoding UTF-8 -source 17 -target 17 -cp "$ANDROID_JAR" -d "$WORK/classes" \
  $(find app/src/main/java "$WORK/gen" -name '*.java')

"$BT/d8" --lib "$ANDROID_JAR" --min-api 26 --output "$WORK" \
  $(find "$WORK/classes" -name '*.class')

cd "$WORK" && zip -q unsigned.apk classes.dex && cd - >/dev/null
"$BT/zipalign" -f 4 "$WORK/unsigned.apk" "$WORK/aligned.apk"

# DEBUG_KEYSTORE : chemin d'une clé stable, pour que les mises à jour
# s'installent par-dessus l'ancienne version (jamais à committer).
KEYSTORE="${DEBUG_KEYSTORE:-$WORK/debug.keystore}"
if [ ! -f "$KEYSTORE" ]; then
  "$JAVA_HOME/bin/keytool" -genkeypair -keystore "$KEYSTORE" -storepass android \
    -keypass android -alias androiddebugkey -keyalg RSA -keysize 2048 \
    -validity 10000 -dname "CN=Android Debug,O=Android,C=US" >/dev/null 2>&1
fi
"$BT/apksigner" sign --ks "$KEYSTORE" --ks-pass pass:android \
  --out "$OUT/app-debug.apk" "$WORK/aligned.apk"
"$BT/apksigner" verify "$OUT/app-debug.apk"
echo "APK prêt : $OUT/app-debug.apk"
