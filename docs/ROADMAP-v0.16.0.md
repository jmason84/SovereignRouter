# Sovereign Router — Commercial & No-Code Expansion Plan (v0.16.0 SPEC)

## 1. Executive Summary & Objectives
Transform Sovereign Router from an internal homelab routing engine into a production-grade, shippable product accessible to non-technical and no-code users. 
- **Core Value Prop:** Plug-and-play AI router that auto-discovers provider models, benchmarks capabilities/tools, enforces strict privacy/policy walls, and gives users intent-based model sets (`sovereign/cheap`, `sovereign/strong`, `sovereign/premium`) with zero configuration.

---

## 2. Phased Implementation Plan

### **Phase 1: Automated Discovery, Probing & Model Sets (Backend & Keeper)**
* **Objective:** Turn API key input into an auto-populated, categorized registry.
* **Tasks:**
  1. Extend `keeper` service to accept provider API keys (OpenRouter, DeepInfra, Cerebras, Anthropic, OpenAI) dynamically via Console or API.
  2. Implement automated tool-calling & reasoning probes (`tools/tooling_battery.py` integration):
     - Test JSON output compliance.
     - Test tool-calling execution vs. hallucination.
     - Measure TTFT and TPS (throughput).
  3. Introduce Curated Model Sets in `registry.json` / gateway routing logic:
     - `sovereign/cheap` (free + cheap paid spillway)
     - `sovereign/strong` (mid-tier reasoning)
     - `sovereign/premium` (top-tier engines)
  4. Enable dynamic intra-set failover (if model A in `sovereign/cheap` hits `upstream_hang` or `429`, failover instantly to model B within the same set).

### **Phase 2: Multi-Device Client Management & Daily Target Sliders**
* **Objective:** Self-service device/client onboarding with granular budgeting.
* **Tasks:**
  1. Generalize `clients.json` management into Console UI (`/admin/clients`).
  2. Add plain-language budget presets: *"Hobbyist ($2/day)"*, *"Team ($20/day)"*, *"Unlimited (alerts only)"*.
  3. Implement per-client lane toggles (e.g., allow/disallow `public-only-free`).
  4. Connect budget counters to real-time Signal/Webhook alert triggers.

### **Phase 3: No-Code UX/UI Overhaul**
* **Objective:** Zero-friction onboarding for non-technical users.
* **Tasks:**
  1. **Onboarding Wizard:** Step 1: Paste API Key → Step 2: Auto-probe progress → Step 3: Select default Model Set.
  2. **Model Matrix Explorer:** Clean UI grouping models by capability (Tool-Capable Free, High-Context Cheap, Fast Code) with probe badges (✅ Tool-Proven, ⚠️ Slow Dribbler).
  3. **Test Drive Simulator:** Interactive chat sandbox to test prompts and visualize the exact routing cascade in real-time.
  4. **1-Command Deploy:** `curl -fsSL https://sovereignrouter.ai/install.sh | bash` wrapper around Docker Compose.

---

## 3. Testing & Verification Strategy
- **Unit Tests:** Expand pytest suite (`tests/`) to cover dynamic model set resolution and intra-set failover.
- **Integration Tests:** Run `tests/e2e_live.py` against mock upstreams with simulated probe failures.
- **Staging Canary:** Deploy to VM103 canary stack (stack 12) for 48-hour soak before production rollout.

---

## 4. Documentation & Persistence
- **GitHub:** Committed to `docs/ROADMAP-v0.16.0.md` in `jmason84/SovereignRouter`.
- **JordanOS Vault:** Proposing update to the knowledge engine via `knowledge_propose_update`.
