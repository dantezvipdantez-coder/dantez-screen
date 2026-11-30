# DANTEZ SCREEN — Android companion

This repository contains the existing web operator panel/signaling service and a native Android screen-sharing companion.

## Android companion

The Android app is a separate Kotlin application in `app/`. It uses Android's MediaProjection consent dialog and a foreground service. Screen capture does not start until the user explicitly approves the system dialog. The app does not request camera or microphone access and provides a persistent notification with a stop action.

The app currently expects:
1. An active invitation created by the existing web panel.
2. The user to complete the existing web invitation and separate screen-sharing consent step.
3. The 32-character invitation token and the current secure WSS signaling URL to be entered into the Android app.

The WSS address must be the live address of the signaling tunnel configured for the existing server. Temporary Cloudflare quick-tunnel URLs can change when the tunnel restarts.

## Build

A GitHub Actions workflow builds a debug APK:
- Open **Actions → Build Android APK**.
- Wait for the workflow to finish successfully.
- Download the `dantez-screen-debug` artifact from the completed run and extract `app-debug.apk`.

This is an early development build. Do not distribute it as a production release until the Android device test, end-to-end WebRTC test, and security review are complete.

## Important limitations

- The signaling server currently uses a public STUN server only. Some network combinations will require a properly configured TURN relay.
- The operator web client still needs to be tested against the native Android WebRTC SDP/ICE exchange.
- A user must approve Android's system screen-capture prompt for each capture session. Stopping the app/service ends the capture.
