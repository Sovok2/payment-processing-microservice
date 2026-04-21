#!/bin/bash
set -e

echo "[consumer] Starting FastStream worker..."
exec faststream run src.consumer:app --workers 1
