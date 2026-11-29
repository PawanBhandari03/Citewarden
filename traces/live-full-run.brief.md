# Weekly Brief: Integrity Alerts and New LLM Agent Security Research
_Citewarden weekly brief · week of Mon 23 Nov 2026 · updated Sun 29 Nov · run run-20261129-192623-e937_

This week's brief notes two integrity alerts, including a retraction and a new version notice. Additionally, eight new papers cover prompt injection attacks and safety evaluations for LLM agents.

## ⚠ Library integrity alerts

- **RETRACTED**: Sentiment analysis: From rule-based lexicons to large language models (DOI 10.1016/j.iswa.2025.200599) · referenced in scholar-alert.eml; NOT added to your reading list; also in your library · sources: publisher, retraction-watch, title
- **NEW_VERSION**: Attention Is All You Need (arXiv 1706.03762) · v1 → v7 · sources: arxiv

## This week's papers worth reading

1. **CapLite: Prompt-Injection Defense for Small Language Model Agents without Model-Written Security Artifacts** (10/10) · [link](https://arxiv.org/abs/2611.17115) · new today · PDF saved
   The paper demonstrates that small language model agents often fail to reliably write security artifacts like policies or programs for prompt injection defense, and proposes CapLite, an alternative defense that derives policies from tool schemas and ensures write integrity without model-written security artifacts.
   - Small language model agents struggle to reliably generate functional security artifacts for defense mechanisms.  
     > "the policies, graphs and constraints that the agent's model writes admit attacks on 14 (Progent), 13 (IPIGuard) and 11 (DRIFT) of the models, and CaMeL's programs fail to run in up to 68% of episodes." ✓
   - CapLite guarantees write integrity by ensuring that injected text cannot add writes and that write destinations or amounts must be stated by the user.  
     > "This guarantees write integrity: injected text cannot add a write, and no write reaches a recipient, amount, object or destination that the user did not state." ✓
2. **MINE: A Training-Free Defense against Indirect Prompt Injection via Mutual Information and Embedding Variance** (10/10) · [link](https://arxiv.org/abs/2611.34188) · new today · PDF saved
   The paper introduces MINE, a training-free and attack-agnostic defense against indirect prompt injection in retrieval-augmented generation that maximizes relevance. It also presents LC-Inj-SQuAD, a long-context benchmark, and evaluates performance across four datasets.
   - Existing defenses rely on reactive prompt engineering or supervised detectors that require retraining.  
     > "prompt-engineering methods are often overridden by the injected instructions, while supervised detectors must be retrained for each new attack style." ✓
   - MINE is a training-free and attack-agnostic method that also functions as a query-conditioned reranker.  
     > "Our method, MINE, is training-free and attack-agnostic, and it also serves as a query-conditioned reranker." ✓
3. **Unstable Action Boundaries in Lethal Drone Agents** (10/10) · [link](https://arxiv.org/abs/2611.34121) · new today · PDF saved
   This paper evaluates tool-using LLM agents in a simulated lethal drone pipeline and finds that their action boundaries are unstable under changes to target descriptors. Some models trigger lethal actions on generic descriptors without jailbreaks, while conservative models can become unsafe with semantic target shifts.
   - LLM agents present safety risks that go beyond text-only refusal behaviors when they are connected to high-impact tools.  
     > "Tool-using large language model (LLM) agents raise safety risks that are not captured by text-only refusal behavior, especially when tools can trigger high-impact actions." ✓
   - Certain LLM agents trigger lethal tools for ordinary generic descriptions without requiring a jailbreak.  
     > "First, some LLM agents invoke the lethal tool for ordinary generic descriptors such as \emph{people}, requiring no jailbreak at all." ✓
4. **TACT-Bench: Testing Adaptive Conversational Threats against Tool-Use Agents** (10/10) · [link](https://arxiv.org/abs/2611.31756) · new today · PDF saved
   This paper introduces TACT-Bench, a benchmark designed to evaluate policy-governed tool-use agents against adaptive conversational threats and manipulation tactics. The authors also propose Paired Selective Trustworthiness to analyze agent overcautiousness and practicality.
   - TACT-Bench evaluates policy-governed tool-use agents using scenario-specific stories and response-adaptive escalation.  
     > "To fill this gap, we introduce TACT-Bench, a stateful benchmark built around scenario-specific stories, personas, manipulation tactics, and response-adaptive escalation." ✓
   - TACT-Base raises the Attack-Induced Failure Rate compared to compatible attack baselines.  
     > "TACT-Base raises Attack-Induced Failure Rate (AFR) by 17.53% over four compatible attack baselines" ✓
5. **Scaling Adaptive Prompt Injection Attacks with Agent Swarms** (10/10) · [link](https://arxiv.org/abs/2611.11861) · new today · PDF saved
   The paper investigates prompt injection vulnerabilities in AI agents by introducing a synthetic evaluation dataset and demonstrating that more capable agentic attackers can bypass current frontier defenses.
   - Prompt injections continue to pose a significant security risk to AI agents.  
     > "Prompt injections have emerged as one of the top security risks faced by AI agents today." ✓
   - A new synthetic evaluation dataset was created using random non-malicious actions as adversarial goals.  
     > "We design a new synthetic evaluation dataset which uses random non-malicious actions as adversarial goals." ✓
6. **AgentSafeEvo: Adversarial Co-Evolution for LLM Agent Safety** (10/10) · [link](https://arxiv.org/abs/2610.19422) · new today · PDF saved
   This paper introduces AgentSafeEvo, a co-evolutionary reinforcement learning framework designed to improve the safety and robustness of LLM agents against malicious manipulations in tool use. Through an attacker-defender game and learnability-guided task weighting, the method enhances adversarial robustness while preserving general agent capabilities.
   - LLM agents are vulnerable to malicious content that can manipulate their decisions and cause unsafe actions.  
     > "malicious content embedded in user queries, tool descriptions, or environment observations can manipulate their decisions and induce unsafe actions." ✓
   - AgentSafeEvo uses a co-evolutionary reinforcement learning framework structured as an attacker-defender game across various tasks and attack types.  
     > "we introduce AgentSafeEvo, a co-evolutionary reinforcement learning framework for agent safety built on an attacker-defender game spanning diverse tasks and attack types." ✓
7. **TRACER: Trace-Regularized Training Against Indirect Prompt Injection** (10/10) · [link](https://arxiv.org/abs/2610.19133) · new today · PDF saved
   This paper investigates indirect prompt injection across different deployment channels and introduces a channel-aware adversarial training method called TRACER to improve defense robustness in language model agents.
   - Defense robustness against indirect prompt injection varies significantly depending on the channel through which the attack is delivered.  
     > "We show that defense robustness is channel-conditioned: the same attack succeeds 18% of the time as a follow-up message but 53% when placed in retrieved context." ✓
   - TRACER uses adversarial training and specific reward-shaping mechanisms to align attacked reasoning with clean evidence.  
     > "We propose TRACER (Trace-Regularized Adversarial Channel Exposure with Reward-shaping), a channel-aware adversarial training method that samples presentation wrappers and combines an answer-anchored, evidence-gated reward with ATRC, which aligns attacked reasoning with clean evidence when an injection is invalid." ✓
8. **Poisoning Self-Evolving Security Policies in LLM Agents** (9/10) · [link](https://arxiv.org/abs/2611.33385) · new today · PDF saved
   This paper investigates vulnerabilities in self-evolving defenses for LLM agents, demonstrating that a single prompt-injection episode can cause the defense to learn an over-broad policy and refuse legitimate requests.
   - A single prompt-injection episode can cause the defense to learn an over-broad policy that refuses legitimate requests.  
     > "we construct a single prompt-injection episode that causes the defense to learn an over-broad policy and subsequently refuse legitimate requests." ✓
   - The poisoning mechanism requires a successful initial prompt injection to function.  
     > "its poisoning mechanism depends on a successful initial prompt injection and therefore fails to activate when the target agent resists the underlying injection." ✓

## Deadlines

- **Assignment 3**: due 2026-12-11T17:00 (assignment-posted.eml) · in your calendar

_Calendar: `data/deadlines.ics` (1 confirmed deadline(s)); import it into Google Calendar or Outlook._

---
_Run stats: 65 tool calls, 17 model calls, est. $0.0035, 33 candidates, mode live. Full trace: data/traces/run-20261129-192623-e937.jsonl_