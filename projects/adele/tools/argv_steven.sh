#!/bin/sh
# A steven that says where it was started and with what, then exits.
echo "cwd=$(pwd -P)"
echo "argv=$*"
