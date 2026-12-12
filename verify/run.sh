#!/usr/bin/env bash
# 跑 verify/Verify.java：验证 skill 里所有「实测」结论。
# 用法：bash verify/run.sh [magic-api 版本] [magic-script 版本]
set -euo pipefail

API_VERSION="${1:-2.2.2}"
MS_VERSION="${2:-1.9.0}"
SPRING_VERSION="${SPRING_VERSION:-5.3.39}"
COMMONS_VERSION="${COMMONS_VERSION:-3.12.0}"
SLF4J_VERSION="${SLF4J_VERSION:-1.7.36}"

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

fetch() { curl -fsSL -o "$WORK/$2" "$1"; }
M=https://repo1.maven.org/maven2

echo "下载依赖到 $WORK ..."
fetch "$M/org/ssssssss/magic-api/$API_VERSION/magic-api-$API_VERSION.jar"                 magic-api.jar
fetch "$M/org/ssssssss/magic-script/$MS_VERSION/magic-script-$MS_VERSION.jar"            magic-script.jar
fetch "$M/org/springframework/spring-jdbc/$SPRING_VERSION/spring-jdbc-$SPRING_VERSION.jar"       spring-jdbc.jar
fetch "$M/org/springframework/spring-core/$SPRING_VERSION/spring-core-$SPRING_VERSION.jar"       spring-core.jar
fetch "$M/org/springframework/spring-beans/$SPRING_VERSION/spring-beans-$SPRING_VERSION.jar"     spring-beans.jar
fetch "$M/org/springframework/spring-tx/$SPRING_VERSION/spring-tx-$SPRING_VERSION.jar"           spring-tx.jar
fetch "$M/org/apache/commons/commons-lang3/$COMMONS_VERSION/commons-lang3-$COMMONS_VERSION.jar"  commons-lang3.jar
fetch "$M/org/slf4j/slf4j-api/$SLF4J_VERSION/slf4j-api-$SLF4J_VERSION.jar"                       slf4j-api.jar

CP="$WORK/magic-api.jar:$WORK/magic-script.jar:$WORK/spring-jdbc.jar:$WORK/spring-core.jar:$WORK/spring-beans.jar:$WORK/spring-tx.jar:$WORK/commons-lang3.jar:$WORK/slf4j-api.jar"

echo "编译 ..."
javac -nowarn -cp "$CP" -d "$WORK" "$DIR/Verify.java"

echo "运行（magic-api $API_VERSION / magic-script $MS_VERSION）..."
java -cp "$CP:$WORK" Verify
