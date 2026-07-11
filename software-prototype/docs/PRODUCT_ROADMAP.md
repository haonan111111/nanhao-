# 3D Hologram AI Companion Product Roadmap

## Current Answer

From the current prototype state, the product has two finish lines:

- Software MVP demo: about 3 major stages remain.
- Sellable, maintainable product: about 9 major stages remain.

This roadmap treats "finished" as a safe, reliable, user-testable product, not only a visual demo.

## Software MVP Demo Finish Line

1. Safety and privacy policy layer
   - Make capability boundaries visible in backend and frontend.
   - Keep full conversation history off by default.
   - Clearly disclose mock providers.

2. Real AI provider integration
   - Connect one real LLM provider.
   - Add real ASR/TTS provider gates.
   - Keep provider fallback explicit and visible.
   - Current progress: provider readiness status is implemented; real provider calls still require valid external credentials and runtime verification.

3. Mobile-device control loop
   - Define phone-to-device control protocol.
   - Validate command polling, acknowledgements, reconnects, and failures.
   - Keep local mock runner as regression test.
   - Current progress: command polling, acknowledgement, adapter status, adapter probe, and the repeatable MVP demo check are implemented for the local mock loop.

4. Persona and interaction MVP
   - Finalize one bounded target persona.
   - Implement homecoming, wake, idle, reminder, and simple memory flows.
   - Run repeated smoke tests with real user prompts.
   - Current progress: a scripted MVP demo check now covers homecoming, companion chat, reminder creation, and memory privacy.

## Sellable Product Finish Line

1. Product policy and risk boundaries
   - Privacy, age/consent, memory, clinical boundary, and provider disclosure.

2. Hardware sample validation
   - Display module, speaker, microphone, thermal, power, latency, and durability.

3. Device communication architecture
   - Wi-Fi/BLE/serial/HTTP decision.
   - Pairing, reconnect, firmware update path, and command acknowledgement.

4. AI service architecture
   - LLM, ASR, TTS, content safety, rate limits, retry, observability, and cost control.

5. Avatar content pipeline
   - Character assets, motion states, idle animations, speech states, and error states.

6. User experience and app control
   - First-run setup, permissions, device pairing, settings, memory controls, and delete controls.

7. Data security and privacy implementation
   - Data minimization, encryption where needed, local/remote data split, logs, deletion, and export.

8. Reliability and production testing
   - Long-run device tests, network-failure tests, provider-failure tests, and regression automation.

9. Pilot launch and iteration
   - Small user test, issue triage, content tuning, hardware feedback, and production readiness review.

## Decision Rule

If a missing tool, SDK, runtime, provider, or hardware capability affects later product safety or reliability, do not silently downgrade. Stop, document the gap, and decide whether to install, purchase, replace, or defer it explicitly.
