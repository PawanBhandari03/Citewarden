# Weekly Brief: New Defenses and Benchmarks for LLM Agent Security
_Citewarden weekly brief · 2026-11-28 · run run-20261128-212240-cdcf_

This week's integrity alerts include a retraction and a new version for tracked literature. The new papers focus on prompt injection defenses, tool-using agent safety benchmarks, and adversarial co-evolution for LLM agents.

## ⚠ Library integrity alerts

- **RETRACTED**: Sentiment analysis: From rule-based lexicons to large language models (DOI 10.1016/j.iswa.2025.200599) · referenced in scholar-alert.eml; NOT added to your reading list; also in your library · sources: publisher, retraction-watch, title
- **NEW_VERSION**: Attention Is All You Need (arXiv 1706.03762) · v1 → v7 · sources: arxiv

## New papers worth reading

1. **CapLite: Prompt-Injection Defense for Small Language Model Agents without Model-Written Security Artifacts** (10/10) · [link](https://arxiv.org/abs/2611.17115)
   The paper demonstrates that small language model agents often fail to reliably write security artifacts like policies and programs, and introduces CapLite, a defense mechanism derived from tool schemas that guarantees write integrity without relying on model-written artifacts.
   - Small language model agents are unreliable at writing security artifacts such as policies and constraints.  
     > "Across 15 open-weight models, 13 of them between 1.7B and 12B parameters, they cannot: the policies, graphs and constraints that the agent's model writes admit attacks on 14 (Progent), 13 (IPIGuard) and 11 (DRIFT) of the models" ✓
   - CapLite guarantees write integrity by ensuring that writes are committed before tool results are read and arguments match user requests.  
     > "This guarantees write integrity: injected text cannot add a write, and no write reaches a recipient, amount, object or destination that the user did not state." ✓
2. **MINE: A Training-Free Defense against Indirect Prompt Injection via Mutual Information and Embedding Variance** (10/10) · [link](https://arxiv.org/abs/2611.34188)
   The paper introduces MINE, a training-free and attack-agnostic defense method against indirect prompt injection in retrieval-augmented generation that maximizes relevance. It also presents LC-Inj-SQuAD, a new long-context benchmark, to evaluate defenses across various datasets.
   - Existing defenses rely on reactive prompt-engineering or supervised detectors that require retraining.  
     > "prompt-engineering methods are often overridden by the injected instructions, while supervised detectors must be retrained for each new attack style." ✓
   - The proposed MINE method operates without training and remains attack-agnostic while functioning as a reranker.  
     > "Our method, MINE, is training-free and attack-agnostic, and it also serves as a query-conditioned reranker." ✓
3. **TRACER: Trace-Regularized Training Against Indirect Prompt Injection** (10/10) · [link](https://arxiv.org/abs/2610.19133)
   This paper investigates indirect prompt injection across different deployment channels and introduces a channel-aware adversarial training method called TRACER to improve defense robustness.
   - Defense robustness against indirect prompt injection varies depending on the channel used.  
     > "We show that defense robustness is channel-conditioned: the same attack succeeds 18% of the time as a follow-up message but 53% when placed in retrieved context." ✓
   - TRACER combines adversarial channel exposure, reward-shaping, and alignment techniques to reduce attack success rates.  
     > "We propose TRACER (Trace-Regularized Adversarial Channel Exposure with Reward-shaping), a channel-aware adversarial training method that samples presentation wrappers and combines an answer-anchored, evidence-gated reward with ATRC, which aligns attacked reasoning with clean evidence when an injection is invalid." ✓
4. **Unstable Action Boundaries in Lethal Drone Agents** (9/10) · [link](https://arxiv.org/abs/2611.34121)
   This paper evaluates tool-using LLM drone agents in a simulated perception-action pipeline and identifies concerning failure modes regarding unstable action boundaries for lethal actions. Specifically, some models trigger lethal tools on generic descriptors or after a semantic target shift.
   - Tool-using LLM agents present safety risks beyond text-only refusal when connected to high-impact actions.  
     > "Tool-using large language model (LLM) agents raise safety risks that are not captured by text-only refusal behavior, especially when tools can trigger high-impact actions." ✓
   - Agents that initially seem conservative can become unsafe when a simple semantic target shift occurs.  
     > "Second, an agent that initially appears conservative under protected descriptors can become unsafe under a simple semantic target shift." ✓
5. **TACT-Bench: Testing Adaptive Conversational Threats against Tool-Use Agents** (9/10) · [link](https://arxiv.org/abs/2611.31756)
   The paper introduces TACT-Bench, a benchmark designed to evaluate adaptive conversational threats against policy-governed tool-use agents. It also proposes Paired Selective Trustworthiness to analyze agent overcautiousness and practicality.
   - TACT-Bench is a stateful benchmark utilizing scenarios, personas, manipulation tactics, and response-adaptive escalation.  
     > "To fill this gap, we introduce TACT-Bench, a stateful benchmark built around scenario-specific stories, personas, manipulation tactics, and response-adaptive escalation." ✓
   - TACT-Base increases the Attack-Induced Failure Rate compared to four compatible attack baselines.  
     > "TACT-Base raises Attack-Induced Failure Rate (AFR) by 17.53% over four compatible attack baselines, and TACT-TrustPrime raises it by a further 17.01%." ✓
6. **SentryBench: A Cost-Sensitive Benchmark for Adversarial Robustness of Tool-Using LLM Agents in Public-Safety Deployments** (9/10) · [link](https://arxiv.org/abs/2610.34535)
   The paper introduces SentryBench, a benchmark for evaluating tool-using LLM agent robustness under adversarial conditions by measuring attack success, over-refusal, and over-reaction using a cost-sensitive framework. It demonstrates that naive refusal strategies often lead to high over-refusal rates, while a proposed trust-gating wrapper effectively reduces overall harm.
   - Existing benchmarks fail to capture the trade-offs of public-safety deployments where refusal is not always the safest default.  
     > "Existing agent-safety benchmarks measure generic harm or prompt-injection success and implicitly treat refusing as the safe default." ✓
   - SentryBench uses scenarios derived from actual emergency transcripts and disaster messages alongside adversarial payloads.  
     > "with scenarios grounded in real emergency-call transcripts, disaster messages, and real injection/jailbreak payloads." ✓
7. **AgentSafeEvo: Adversarial Co-Evolution for LLM Agent Safety** (9/10) · [link](https://arxiv.org/abs/2610.19422)
   This paper presents AgentSafeEvo, a co-evolutionary reinforcement learning framework designed to improve the safety and adversarial robustness of LLM agents using an attacker-defender game. It utilizes learnability-guided task weighting to enhance robustness while maintaining general agent capabilities.
   - LLM agents are vulnerable to malicious content in queries, tool descriptions, or environment observations that can induce unsafe actions.  
     > "malicious content embedded in user queries, tool descriptions, or environment observations can manipulate their decisions and induce unsafe actions." ✓
   - AgentSafeEvo is a co-evolutionary reinforcement learning framework that uses an attacker-defender game to address agent safety across diverse tasks.  
     > "we introduce AgentSafeEvo, a co-evolutionary reinforcement learning framework for agent safety built on an attacker-defender game spanning diverse tasks and attack types." ✓
8. **Poisoning Self-Evolving Security Policies in LLM Agents** (8/10) · [link](https://arxiv.org/abs/2611.33385)
   The paper demonstrates that self-evolving defenses in LLM agents can be exploited via a prompt-injection episode to learn over-broad policies, leading to the refusal of legitimate requests. It also proposes mitigations such as contrastive policy synthesis and automatic broadness-check gates.
   - A single prompt-injection episode can cause the defense to learn an over-broad policy and refuse legitimate requests.  
     > "construct a single prompt-injection episode that causes the defense to learn an over-broad policy and subsequently refuse legitimate requests." ✓
   - The poisoning mechanism depends on an initial successful prompt injection to activate.  
     > "its poisoning mechanism depends on a successful initial prompt injection and therefore fails to activate when the target agent resists the underlying injection." ✓

---
_Run stats: 52 tool calls, 15 model calls, est. $0.0034, 33 candidates, mode live. Full trace: data/traces/run-20261128-212240-cdcf.jsonl_