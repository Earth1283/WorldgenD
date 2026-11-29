#!/usr/bin/env bash
# Packages the current engine, its dependencies, and the launchers. Needs JDK 25.
set -euo pipefail
cd "$(dirname "$0")"
JDK="${JAVA_HOME:-$(dirname "$(dirname "$(readlink -f "$(command -v java)")")")}"
export JAVA_HOME="$JDK"

main=Wrap
output=worldgend-wrap.jar
sources=(src/*.java)
if [[ ${1:-} == --quick-launch ]]; then
  main=Main
  output=../../quick-launch-jar/worldgend.jar
  sources=(src/Main.java src/SelfAgent.java)
fi

gradle=(../gradlew -p .. -q -Dorg.gradle.java.installations.paths="$JDK" printRuntimeClasspath)
classpath=$("${gradle[@]}" --offline 2>/dev/null | tail -n 1) || classpath=$("${gradle[@]}" | tail -n 1)
IFS=: read -ra entries <<<"$classpath"

work=$(mktemp -d "$(dirname "$output")/.worldgend-build.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
mkdir "$work/stage"
for entry in "${entries[@]}"; do
  if [[ -d $entry ]]; then
    cp -r "$entry"/. "$work/stage/"
  elif [[ -f $entry ]]; then
    (cd "$work/stage" && "$JDK/bin/jar" xf "$entry")
  fi
done
"$JDK/bin/javac" --release 8 -Xlint:-options -d "$work/stage" "${sources[@]}"
rm -rf "$work/stage/META-INF/versions"
rm -f "$work/stage/META-INF/"{MANIFEST.MF,*.SF,*.RSA,*.DSA}
find "$work/stage" -name module-info.class -delete

cat > "$work/manifest.txt" <<M
Main-Class: $main
Launcher-Agent-Class: SelfAgent
Can-Retransform-Classes: true
Add-Opens: java.base/java.lang
M
"$JDK/bin/jar" cfm "$work/worldgend.jar" "$work/manifest.txt" -C "$work/stage" .
mv "$work/worldgend.jar" "$output"
