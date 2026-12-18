# MiniLM embeddings versus TF-IDF: the benchmark

Run 18 December 2026. Question: should local MiniLM embeddings replace
the TF-IDF text similarity in `scoring/textsim.py` as the default?

Short answer: no. TF-IDF stays the default. MiniLM ships as an
optional, off-by-default module (`scoring/embeddings.py`) for users
who want it, because it won one slice that matters and lost the rest.

## Setup

- 1,424 real job postings fetched that day from nine public Greenhouse
  boards: Airbnb, Coinbase, Discord, Figma, GitLab, Instacart,
  Pinterest, Reddit and Robinhood. Title plus full posting text.
- Three written profiles: senior product manager (platform and APIs),
  senior backend engineer, data analyst.
- A posting counted as relevant when its title matched the profile's
  role family, with marketing, sales, support, recruiting and similar
  titles excluded. Title labels are a rough ground truth, stated as
  such: a relevant job with an odd title counts against both methods
  equally.
- TF-IDF used the same maths as `scoring/textsim.py`, with the full
  1,424 postings as the IDF corpus.
- MiniLM was all-MiniLM-L6-v2 (Apache-2.0) run locally through ONNX,
  mean-pooled and normalised, title plus the first part of the posting
  truncated to 128 tokens. The 90 MB model file is not in this repo;
  users download it themselves. Nothing left the machine.

## Results

| Profile | Relevant | TF-IDF AUC | MiniLM AUC | TF-IDF P@10 | MiniLM P@10 | TF-IDF recall@50 | MiniLM recall@50 |
|---|---|---|---|---|---|---|---|
| Product manager | 64 | 0.838 | 0.782 | 0.2 | 0.5 | 0.188 | 0.266 |
| Backend engineer | 241 | 0.941 | 0.777 | 0.8 | 0.7 | 0.187 | 0.129 |
| Data analyst | 29 | 0.965 | 0.863 | 0.4 | 0.4 | 0.552 | 0.345 |

AUC measures the whole ranking. Precision at 10 measures the first
screen the user actually reads. Recall at 50 measures how much of the
relevant set survives into a shortlist.

## Reading the result

TF-IDF won the whole ranking on all three profiles, by a wide margin
on two of them. Job postings repeat the exact skill words a profile
uses, and word overlap rewards that directly.

MiniLM won the product manager top of the list: half its first ten
were product manager roles against TF-IDF's two, and it found more of
the relevant set inside fifty. Its top five were all senior product
manager roles. TF-IDF's top five included a pricing strategist and a
product designer, because those postings share platform and API words.

Cost matters too. Embedding all 1,424 postings took about ten minutes
on the throttled test machine; TF-IDF scoring is effectively instant
and needs no download. A vector store would add a heavy dependency to
hold vectors that, on this evidence, rank worse overall. No vector
store ships.

## Decision

- TF-IDF remains the default similarity, labelled honestly as word
  overlap, with shared terms shown.
- `scoring/embeddings.py` ships for users who install onnxruntime and
  download the model. It is off unless configured, and its result
  shape matches TF-IDF so callers can swap it in.
- A hybrid (TF-IDF ranking, MiniLM re-ranking the top slice for
  product roles) is the obvious next experiment. It is not shipped on
  the strength of one benchmark; it needs a second run with better
  labels first.

## Limits

One day, one board platform, title-based labels, 128-token truncation
for MiniLM, and three profiles written for the test rather than taken
from real users. Any of those could move the numbers. The gap on AUC
is large enough that the default decision is safe; the product
manager top-k result is interesting, not proven.
