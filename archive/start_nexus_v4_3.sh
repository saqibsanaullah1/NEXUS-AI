#!/usr/bin/env bash

set -euo pipefail

cd "$(dirname "$0")"

source .venv/bin/activate

echo "=== NEXUS v4.2 STARTUP ==="

echo "Checking audio devices..."

if pactl list short sources | grep -q 'nexus_aec_mic' &&
   pactl list short sinks | grep -q 'nexus_aec_speaker'; then

    echo "✅ WebRTC AEC already available."

else
    echo "🔧 Activating WebRTC Echo Cancellation..."

    if ! pactl load-module module-echo-cancel \
        source_name=nexus_aec_mic \
        sink_name=nexus_aec_speaker \
        aec_method=webrtc; then

        echo "❌ Unable to initialize AEC."
        exit 1
    fi
fi

if ! pactl list short sources | grep -q 'nexus_aec_mic'; then
    echo "❌ AEC microphone missing."
    exit 1
fi

if ! pactl list short sinks | grep -q 'nexus_aec_speaker'; then
    echo "❌ AEC speaker missing."
    exit 1
fi

echo "✅ Audio devices verified."
echo "🚀 Starting NEXUS v4.2..."

exec python nexus_v4_3.py
