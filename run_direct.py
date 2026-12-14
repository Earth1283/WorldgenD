#!/usr/bin/env python3
"""runs wgd by invoking java directly so that STDOUT doesn't get screwed as badly

Usage: python3 run_direct.py -Xms16g -Xmx16g -XX:+UseParallelGC -Dscheduler=orion
"""
import os
import subprocess
import sys

root = os.path.dirname(os.path.abspath(__file__))

build_tasks = ["printRuntimeClasspath"]
if any(arg.startswith("-javaagent:build/libs/orion-agent.jar") for arg in sys.argv[1:]):
    build_tasks.insert(0, "agentJar")

classpath = subprocess.run(
    ["./gradlew", "-q", "--console=plain", *build_tasks],
    cwd=root, capture_output=True, text=True, check=True,
).stdout.strip().splitlines()[-1]

args = sys.argv[1:]
if ("-Dscheduler=orion5.10" in args and "-XX:+UseParallelGC" in args
        and not {"-XX:+UseCompactObjectHeaders", "-XX:-UseCompactObjectHeaders"}.intersection(args)):
    args = ["-XX:+UseCompactObjectHeaders", *args]
vector = {f"-Dscheduler=orion5.{i}" for i in (1, 2, 5, 6, 7, 8, 9, 10)}
if vector.intersection(args) or "-Dorion.patchDensitySimd=true" in args:
    if "--add-modules=jdk.incubator.vector" not in args:
        args = ["--add-modules=jdk.incubator.vector", *args]
os.execvp("java", ["java", *args, "-cp", classpath, "io.github.eath1283.worldgend.HeadlessWorldgenKt"])
