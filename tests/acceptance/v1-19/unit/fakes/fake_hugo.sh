#!/bin/sh
# A stand-in for Hugo in the unit tests: answers `version`, otherwise does nothing.
case "$1" in version) echo "hugo v0.165.0+extended linux/amd64 BuildDate=unknown" ;; esac
exit 0
