# Local AI over our content: recommendation

Status: DEV reopened the idea on 2026-12-08 ("Let's explore the local AI option"), after it was set aside
earlier the same day (DECISIONS.md, NOMAD ideas). **DEV's choice (A1, 2026-12-08): "Build A and B now, C after
the first real stage.py index run. Stop there."** So stages A and B are built (phase2/README.md, "Ask a
question"), stage C waits in TODO.md, and stages D and E are not planned. The meaning model ended up inside the laptop
system (the tail, about 37 MB plus the program), not in `00-apps/ai/`, so it costs no space on `info_partition`. Items marked **[GUESS]** are not measured. Sizes are decimal (1 GB = 1,000,000,000 bytes); free space
per profile is from `python3 content/totals.py` on 2026-12-08.

## The ask

Could the booted laptop answer a typed question ("my child has a fever of 103, what do I do?") from what is
already on the drive, the way Project NOMAD does with Ollama + Qdrant, without making things up?

## Our constraints (why NOMAD's setup does not fit as is)

| NOMAD | Us |
|---|---|
| Always-on home server, Docker, 32 GB RAM or a GPU | Booted from a USB on whatever laptop is at hand: old ones with 4 GB, newer ones with 8 GB, maybe some with 16 GB **[GUESS: DEV's exact RAM unknown]** |
| Index built and stored on the server's disk | Nothing is saved between boots, so any index must be built on the workstation and shipped read-only on the drive |
| Llama 3.1 8B + Qdrant, about 25 GB | usb64 has 7.3 GB free (14%), usb128 18.5 GB (20%), usb256 31.9 GB (15%); usb512 has only ~3 GB above its 20% growth reserve |
| Users are hobbyists | Users are a stressed, non-technical family; a wrong medical answer is the worst failure we can ship |
| One person at the screen | Phones join over the hotspot too; one laptop CPU serves everyone |

## The key choice: quote and link, or let the model write

| | **Quote and link** (search finds passages; the page shows them word for word, with a link to the source page) | **Free-text generation** (a model writes an answer from retrieved passages, with citations) |
|---|---|---|
| Can it make things up? | No. Every word shown is from a book on the drive. It can show the *wrong* passage, but the reader sees the source. | Yes. Retrieval lowers it but does not remove it: a 2026 study found only 27-41% of citations from RAG systems fully supported the sentence they were attached to ([VERICITE, BioNLP 2026](https://aclanthology.org/2026.bionlp-1.62/)). Small models are worse at this than large ones **[GUESS from general results; no study of 1-4B models on citations found]**. |
| Works on a 4 GB laptop and on phones? | Yes (the work is a search plus a small ranking model, or no model at all). | Only on 8 GB+ laptops; phones wait in line for the laptop's CPU. |
| Speed | Under a few seconds **[GUESS]**. | 20 s to several minutes per answer on CPU (see speeds below). |
| Space | 0 to ~2 GB per profile. | +1 to +6 GB per model. |

**Recommendation:** build "quote and link" first; it gives most of the benefit (ask in plain words, land on
the right page of the right book) with none of the made-up-answer risk. Treat model-written text as a later,
optional experiment, and for medical questions only ever let the model *pick and order* sentences from the
sources, never write its own (stage D below).

## Model options for CPU-only laptops

All open-weight models below run in [llama.cpp](https://github.com/ggml-org/llama.cpp) (one program, no
Python, no Docker, a built-in web page and an HTTP API), as GGUF files read straight from the drive. Files
would live in `00-apps/ai/` on `info_partition` (exFAT), not in the 8 GB tail.

### Generative models (for stages D and E)

| Model (licence) | File at Q4_K_M | RAM needed in use **[GUESS]** | Fits laptop | Notes |
|---|---|---|---|---|
| Qwen3.5 0.8B (Apache-2.0) | ~0.6 GB **[GUESS]** | ~1.5 GB | 4 GB | Too weak to trust with reading medical text **[GUESS]**; usable for re-ranking. |
| Qwen3.5 2B (Apache-2.0) | ~1.4 GB **[GUESS]** | ~2.5 GB | 8 GB | Smallest that may do "pick the sentences that answer this" well **[GUESS]**. |
| Gemma 4 E2B (Apache-2.0) | 3.1 GB ([listing](https://huggingface.co/Mungert/gemma-4-E2B-it-GGUF)) | ~4 GB | 8 GB (tight with Firefox) | ~2.3B effective parameters; runs faster than its file size suggests **[GUESS]**. |
| Phi-4-mini 3.8B (MIT) | ~2.3 GB | ~3.5 GB | 8 GB | Common CPU pick in 2026 laptop tests ([PromptQuorum](https://www.promptquorum.com/local-llms/best-cpu-only-llm)). |
| Qwen3.5 4B (Apache-2.0) | ~2.7 GB **[GUESS]** | ~4 GB | 8 GB (tight) / 16 GB | Best under 5B on one index ([Artificial Analysis](https://artificialanalysis.ai/articles/qwen3-5-small-models)) but wordy in "thinking" mode, which is slow on CPU. |
| Gemma 4 E4B (Apache-2.0) | ~5.3 GB (community build) | ~6.5 GB | 16 GB | Recommended CPU model in one 2026 Xeon test ([DEV](https://dev.to/manoir_yantai_f22f01340f0/-running-llms-on-cpu-in-2026-real-benchmarks-from-a-4-core-xeon-server-a-4-4pll)). |
| Qwen3.5 9B (Apache-2.0) | ~5.5 GB **[GUESS]** | ~7 GB | 16 GB | Closest to NOMAD's Llama 3.1 8B in quality, at a quarter of NOMAD's total size. |

Not recommended: Llama models (own licence, older), medical fine-tunes such as MedGemma (licence says not
for clinical use, and they answer *more* confidently from their own memory, which is what we want to avoid).

### Embedding models (for stages B and C: "meaning" search)

| Model | Size | Notes |
|---|---|---|
| all-MiniLM-L6-v2 / bge-small-en-v1.5 | ~0.03-0.13 GB | Tiny, fast on any CPU, English only (fine for us). |
| EmbeddingGemma 300M | <0.2 GB quantized ([Google](https://developers.googleblog.com/introducing-embeddinggemma/)) | Best under 500M parameters on MTEB English per its paper; slower than MiniLM. |

### Laptop classes

| Laptop | What it can run alongside the live system + Firefox (~2 GB) **[GUESS]** |
|---|---|
| 4 GB RAM, old CPU (DEV's 2011 legacy-BIOS laptop class; may lack AVX **[GUESS]**) | Stages A-C only. A generative model would be too slow (a few words per second at best) and would push the system into swapless out-of-memory. |
| 8 GB RAM, 2016+ CPU | Stages A-C, plus D with a ~2 GB model (Qwen3.5 2B or Phi-4-mini). |
| 16 GB RAM | Everything, including E with a 4-9B model. |

The laptop picks the stage itself at boot from its RAM (for example, the "Write a summary" button only appears
with 7 GB+ free) **[GUESS: design]**.

## Speed and boot-time estimates (all [GUESS], to be measured with `llama-bench`)

CPU generation speed is set mostly by memory bandwidth: roughly words per second ≈ bandwidth ÷ model file size.

| | Old laptop (DDR3, ~10 GB/s) | 2018-2022 laptop (dual-channel DDR4, ~35 GB/s) |
|---|---|---|
| Embedding a question (stage B/C) | ~0.5 s | ~0.1 s |
| Re-ranking 50 Kiwix results with MiniLM (stage B) | ~10 s | ~2 s |
| Reading a 1,500-token prompt of passages, 2B model (stage D) | 1-3 minutes | 10-30 s |
| Writing, 2B model (~1.4 GB) | 3-5 tokens/s | 12-20 tokens/s |
| Writing, 4B model (~2.7 GB) | 1-3 tokens/s | 6-10 tokens/s |
| Writing, 9B model (~5.5 GB) | not usable | 3-5 tokens/s |

The long wait before the first word (reading the passages) is the part people notice; on CPU it is often
longer than the writing itself.

**Boot time:** nothing AI starts at boot, so boot time does not change. The model loads the first time someone
asks: reading a 1.4-3 GB file from the stick takes ~10-30 s on USB 3 and ~1-2 minutes on a USB 2 port
**[GUESS]**. Kiwix and the home page are unaffected.

**Phones:** all work runs on the laptop. Questions are answered one at a time; a second phone sees "waiting
for the laptop, 1 question ahead of you". Stages A-C are fast enough that this rarely matters; D and E are
not.

## Retrieval over our PDFs and ZIMs

We already have most of the plumbing (DECISIONS.md section 6): every ZIM has a Kiwix full-text index, and
`stage.py index` turns the PDFs into per-category "PDF text" ZIMs, one page per PDF page with the file and
page number. So a "passage" can always link back to the exact Kiwix article or PDF page.

- **Keyword search (exists):** finds pages that share words with the question. Misses "heart attack" vs
  "myocardial infarction", "throwing up" vs "vomiting".
- **Re-rank (stage B):** take Kiwix's top ~50 results for the question in the medical, repair and food ZIMs,
  score each snippet against the question with a tiny embedding model, show the best 5. No index to build or
  ship; only the model (~0.1 GB). Still misses pages that share no words, so it pairs with a hand-made
  plain-words list ("throwing up" also searches "vomiting").
- **Meaning search (stage C):** cut the medical, repair and food content into ~200-word passages on the
  workstation, store one small vector per passage, ship the vectors read-only on the drive, search them on
  the laptop. Finds passages with no shared words. No database server (NOMAD's Qdrant is not needed): a flat
  file of 8-bit vectors scanned in full is fast enough at our sizes **[GUESS]**.
  Sizes **[GUESS]**: 384 numbers per passage at 1 byte each = 384 bytes; ~1 million passages (PDFs + WikiMed +
  medicine labels + iFixit) ≈ 0.4 GB of vectors plus ~0.2 GB of offsets. Full Wikipedia is left out (tens of
  millions of passages); Kiwix keyword search stays for it.
  Build time is the real cost: embedding ~200 million words on a workstation CPU could take many hours to
  days **[GUESS]**, so start with the PDFs and medicine labels only.

## Safety measures for medical questions

1. **Emergency card first.** If the question has a red-flag phrase (not breathing, chest pain, heavy
   bleeding, unconscious, choking, stroke signs, poisoning or overdose, severe burn, allergic swelling), the
   page shows a fixed, human-written card at the top ("Call 911 if phones work. Do this now: ...") linking the
   Red Cross and Where There Is No Doctor pages, before any search result. Written once, reviewed by DEV.
2. **Quote only for medical.** Medical answers are passages from the books, word for word, with the book,
   page and a link. No model-written medical sentences in stages A-D.
3. **Numbers are never generated.** A dose, temperature or time on screen must appear word for word in the
   cited passage; any model output with a number not found there is removed before it is shown.
4. **Every sentence checked.** In stage D the model only returns passage and sentence numbers; the page
   builds the answer from those exact sentences, so nothing unchecked reaches the screen.
5. **"Not found" over a guess.** When the best match scores low, the page says "I could not find this on the
   drive" and shows the medical topic page and the Start here books, instead of a weak answer.
6. **Always visible notice:** "This is not a doctor. It shows what the books on this drive say. Read the
   page it came from."
7. **Test before shipping.** A list of ~100 household questions (fever, cuts, burns, dehydration, medicines,
   insulin without power, food spoilage...) with the right source for each, run on the workstation; the
   feature ships only if every answer points to a right source and no answer is dangerous. DEV (and a
   medical friend if possible) reviews the misses **[GUESS: threshold]**.

## Space cost per profile

| Stage | Adds | usb64 (7.3 GB free, 14%) | usb128 (18.5 GB, 20%) | usb256 (31.9 GB, 15%) | usb512 (~3 GB above 20% reserve) | usb1tb (~37 GB above reserve) |
|---|---|---|---|---|---|---|
| A ask box, no model | ~0 | yes | yes | yes | yes | yes |
| B re-rank model | ~0.1 GB + llama.cpp ~0.05 GB | yes | yes | yes | yes | yes |
| C passage vectors | ~0.3-0.6 GB **[GUESS]** | yes (13% free) | yes | yes | yes | yes |
| D 2B-class model | ~1.4-2.3 GB | tight: drops to ~10% | yes | yes | tight | yes |
| E 4-9B model | ~3-6 GB | no | yes (~14-17% free) | yes (~12-14% free) | no, unless something is dropped | yes |

## Staged plan, cheapest first

| Stage | What the family sees | Works on | Space | Effort **[GUESS]** |
|---|---|---|---|---|
| **A. "Ask a question" box** | Type a question in plain words; medical, repair and food passages come back word for word, each with a "read this page" link; emergency card for red-flag questions; plain-words list. Builds on the existing search page. | every laptop and phone | ~0 | small |
| **B. Smarter ranking** | Same page, better order: a tiny model re-ranks Kiwix's results by meaning. | every laptop (4 GB+) | ~0.15 GB | small-medium |
| **C. Meaning search** | Finds the right passage even with no shared words. Vectors built on the workstation by a new `stage.py` step. | every laptop | +0.3-0.6 GB | medium; long build runs |
| **D. "Short answer" button (experiment)** | On 8 GB+ laptops, a 2B-4B model picks and orders the 2-4 source sentences that answer the question; shown with sources. Medical stays sentence-picking only. | 8 GB+ laptops; phones wait their turn | +1.4-2.3 GB | medium + testing |
| **E. Free-text assistant** | NOMAD-style chat answers. | 16 GB laptops | +3-6 GB | medium; high risk for medical |

**Suggested path:** A and B now (they help on every laptop and phone and cannot make things up), C after the
first real `stage.py index` run gives real text sizes, D only as a test on DEV's own laptops with the question
list from safety measure 7, and E not at all for medical (maybe for repair and food on usb1tb).

Also possible later: a [llamafile](https://github.com/mozilla-ai/llamafile) (one file that runs on Windows,
Mac and Linux) in `00-apps/ai/` would give Phase 1 users (no boot) the same search, at the cost of a second
copy of the program **[GUESS: not looked at closely]**.

## New tools this would bring

- Laptop image: llama.cpp `llama-server` (official prebuilt Linux build, ~50 MB, like the static kiwix-serve;
  its CPU detection should cover older processors **[GUESS: check on the 2011 laptop]**). Needs a line in
  `setup-dev.sh` / the package lists when built.
- Workstation: the same llama.cpp program to compute passage vectors (no Python packages; keeps the
  standard-library + PyYAML rule).
- Model files: downloaded by `stage.py` from Hugging Face with a pinned file and SHA-256, like other items.

## Related

Background: [search-recommendation.md](search-recommendation.md) (current search design). Earlier rejection:
DECISIONS.md section 2, "Ideas from Project NOMAD". Other sources: [Gemma 4 announcement coverage](https://wavespeed.ai/blog/posts/what-is-google-gemma-4/),
[Qwen3.5 0.8B card](https://huggingface.co/Qwen/Qwen3.5-0.8B), [llamafile 0.10](https://www.helpnetsecurity.com/2026/03/20/llamafile-0-10-0-released/),
[zim-llm](https://raw.githubusercontent.com/rouralberto/zim-llm/master/README.md) (ZIM to vector store, uses Python packages we avoid).
