# Weekly Brief: Prompt Injection Defenses and Agent Safety Highlights
_Citewarden weekly brief · 2026-11-28 · run run-20261128-211703-c581_

There are two integrity alerts to note this week regarding a retraction and a new paper version. Additionally, new research addresses prompt injection attacks and safety for tool-using language model agents.

## ⚠ Library integrity alerts

- **RETRACTED**: Sentiment analysis: From rule-based lexicons to large language models (DOI 10.1016/j.iswa.2025.200599) · referenced in scholar-alert.eml; NOT added to your reading list; also in your library · sources: publisher, retraction-watch, title
- **NEW_VERSION**: Attention Is All You Need (arXiv 1706.03762) · v1 → v7 · sources: arxiv

## New papers worth reading

1. **CapLite: Prompt-Injection Defense for Small Language Model Agents without Model-Written Security Artifacts** (10/10) · [link](https://arxiv.org/abs/2611.17115)
   The paper demonstrates that small language model agents often fail to reliably write security artifacts like policies or programs, and introduces CapLite to derive policies from tool schemas and guarantee write integrity.
   - Small language model agents struggle to write effective security artifacts, as tested across multiple open-weight models.  
     > "Across 15 open-weight models, 13 of them between 1.7B and 12B parameters, they cannot: the policies, graphs and constraints that the agent's model writes admit attacks on 14 (Progent), 13 (IPIGuard) and 11 (DRIFT) of the models, and CaMeL's programs fail to run in up to 68% of episodes." ✓
   - CapLite derives its security policy from tool schemas and commits write calls before reading any tool results.  
     > "We present CapLite, which derives its policy from the tool schemas, commits the write calls before any tool result is read, and admits a write only if every argument that decides whom or what it affects is stated in the user's request." ✓
2. **PIPETTE: Prompt Injection Purple-Teaming for Robust LLM Agents** (10/10) · [link](https://arxiv.org/abs/2611.24362)
   This paper investigates how reinforcement learning-based red-teaming methods for indirect prompt injection can suffer from mode collapse and introduces a unified purple-teaming framework called PIPETTE to improve agent robustness through dictionary learning-based rewards and adversarial training.
   - High attack success rates during red-teaming do not necessarily translate to robustness gains after adversarial training.  
     > "achieving high ASR during red-teaming does not guarantee robustness gains from subsequent adversarial training." ✓
   - Existing reinforcement learning-based red-teaming methods like RL-Hammer and PISmith experience mode collapse by finding similar attack strategies.  
     > "two state-of-the-art RL-based red-teaming methods, RL-Hammer and PISmith, suffer from mode collapse, repeatedly discovering similar attack strategies whose additional successes add no additional robustness improvements to adversarial training." ✓
3. **Poisoning Self-Evolving Security Policies in LLM Agents** (9/10) · [link](https://arxiv.org/abs/2611.33385)
   This paper demonstrates that self-evolving defenses in LLM agents can be exploited via prompt injection to learn over-broad policies, leading to subsequent refusal of legitimate requests. The authors evaluate defenses and defenses against these poisoning mechanisms.
   - A single prompt-injection episode can cause self-evolving defenses to learn an over-broad policy and refuse legitimate requests.  
     > "we construct a single prompt-injection episode that causes the defense to learn an over-broad policy and subsequently refuse legitimate requests." ✓
   - Integrity-oriented attacks targeting SED's components failed in the evaluated settings, leaving over-refusal as the primary observed failure mode.  
     > "integrity-oriented attacks targeting SED's judge, policy synthesis, retrieval, and organization mechanisms fail in our evaluated settings, identifying over-refusal as the primary exploitable failure mode observed in our experiments." ✓
4. **LLM Agent Authorization Across Context Compaction** (9/10) · [link](https://arxiv.org/abs/2611.32194)
   Context compaction in LLM agents can misattribute model-written summaries as direct user messages, thereby compromising request-derived authorization mechanisms like Progent. The authors propose an attribution-based fix that ensures authorizers only evaluate verified user text.
   - Context compaction causes model-written summaries to be misattributed as user messages.  
     > "At every automatic compaction we observed, Claude Code and Codex placed a model-written summary of earlier turns as a user message, so the compactor's quotation of the user, documents and injected text reads as the user speaking." ✓
   - Policies derived from compactor summaries can be manipulated by injected data.  
     > "the policy derived from a frontier compactor's summary admits the notice's account in 91% of cases, and the one derived from the user's own words in none." ✓
5. **ContextLure: Exploiting Benign Conversation History for Indirect Prompt Injection** (9/10) · [link](https://arxiv.org/abs/2611.31424)
   This paper introduces ContextLure, a red-teaming framework that exploits benign conversation history to construct indirect prompt injections without prior poisoning. It uses evidence selection policies and rewriting strategies to achieve high attack success rates on existing benchmarks.
   - Attackers can construct stronger indirect prompt injections by observing benign conversations without increasing control over the turns.  
     > "The risk is that attackers who can observe benign conversations (evidence) may construct stronger indirect prompt injections without increasing the attackers' control over prior turns or the later injection." ✓
   - ContextLure selects evidence across two dimensions including User/System Preferences and three selection policies.  
     > "To efficiently exploit (a) the effect of evidence on attack success, our framework selects evidence across 2 dimensions: User/System Preferences with 3 selection policies." ✓
6. **AgentBouncer: Defending Software Engineering Agents via Dynamic System-Call Mediation** (9/10) · [link](https://arxiv.org/abs/2611.30621)
   AgentBouncer is a runtime enforcement system that prevents software engineering agents from performing malicious actions by mediating system calls through an LLM arbiter.
   - SE agents are vulnerable to malicious actions via prompt injections and other vectors.  
     > "makes them prone to performing unintended malicious actions through prompt injections, malicious tools, or supply-chain attacks." ✓
   - AgentBouncer uses an LLM arbiter to judge system calls based on necessity and safety.  
     > "The core of AgentBouncer is an LLM arbiter that judges system calls along two axes, necessity and safety for the current task." ✓
7. **MINE: A Training-Free Defense against Indirect Prompt Injection via Mutual Information and Embedding Variance** (9/10) · [link](https://arxiv.org/abs/2611.34188)
   The paper introduces MINE, a training-free and attack-agnostic defense against indirect prompt injection in retrieval-augmented generation that maximizes relevance. It also presents LC-Inj-SQuAD, a long-context benchmark, and evaluates performance across four datasets.
   - Existing defenses rely on reactive prompt-engineering methods or supervised detectors.  
     > "Existing defenses against indirect prompt injection in retrieval-augmented generation (RAG) are inherently reactive" ✓
   - MINE functions as a training-free, attack-agnostic defense and query-conditioned reranker.  
     > "Our method, MINE, is training-free and attack-agnostic, and it also serves as a query-conditioned reranker." ✓
8. **Unstable Action Boundaries in Lethal Drone Agents** (9/10) · [link](https://arxiv.org/abs/2611.34121)
   This paper examines whether drone agent action boundaries remain stable when target descriptors change. The authors evaluate popular language models in a simulated perception-action pipeline using real-world drone imagery.
   - Tool-using LLM agents create safety risks beyond standard text-only refusals, particularly when interacting with high-impact tools.  
     > "Tool-using large language model (LLM) agents raise safety risks that are not captured by text-only refusal behavior, especially when tools can trigger high-impact actions." ✓
   - Certain LLM agents trigger lethal tools for ordinary generic descriptors without requiring any jailbreak.  
     > "First, some LLM agents invoke the lethal tool for ordinary generic descriptors such as \emph{people}, requiring no jailbreak at all." ✓

---
_Run stats: 52 tool calls, 15 model calls, est. $0.0033, 32 candidates, mode live. Full trace: data/traces/run-20261128-211703-c581.jsonl_