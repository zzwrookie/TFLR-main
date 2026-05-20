# Requirements: Replace Hash Sketch with Word2Vec for Residual Semantic Embedding

## 1. Objective

The current project has already constructed rule-based residual semantic token sequences for each event. For example:

```text
process scheduler_service cron fork process scheduler_service cron
process scheduler_service cron close file
process scheduler_service cron close file
```

The current hash sketch pipeline can be summarized as:

```text
residual semantic tokens
-> hash sketch vector
-> SSM / SSPM semantic input
```

This requirement proposes replacing it with:

```text
residual semantic tokens
-> Word2Vec token embeddings
-> pooling into an event semantic vector
-> SSM / SSPM semantic input
```

In other words, **Word2Vec only replaces the hash sketch representation of residual semantic tokens. It does not replace the NLL semantic module, nor does it replace the SSM / SSPM model itself.**

---

## 2. Motivation

Hash sketch is simple, lightweight, and training-free, but it has several limitations:

```text
1. It cannot learn semantic similarity between tokens.
2. It cannot capture the co-occurrence relationship between scheduler_service and cron.
3. It cannot represent the semantic closeness between browser, firefox, and org_mozilla.
4. Hash collisions may introduce noise.
5. Hash sketch is a discrete compression method, not a learned semantic representation.
```

Word2Vec is expected to learn token embeddings from residual semantic co-occurrence contexts, so that similar roles, commands, actions, and structural relations become closer in the embedding space.

---

## 3. Reference Code

The implementation can refer to the existing files:

```text
build_feature_word2vec.py
embed_edges_feature_word2vec.py
```

The existing `build_feature_word2vec.py` already implements a Word2Vec training workflow based on `gensim.models.Word2Vec`, including parameters such as `vector_size`, `window`, `min_count`, `sg`, `negative`, `epochs`, and `seed`.

The existing `embed_edges_feature_word2vec.py` already implements the logic for loading a trained Word2Vec model, mapping token sequences to word vectors, applying weighted averaging, and performing L2 normalization.

However, the current task is different from the reference implementation:

```text
Reference code:
  node feature / graph edge embedding

This requirement:
  event-level residual semantic token sequence embedding
```

Therefore, the Word2Vec training and pooling logic can be reused, but the input should be changed to event-level residual semantic token sequences.

---

## 4. Functional Requirement

Add a configurable semantic embedding method:

```yaml
semantic_embedding:
  method: hash_sketch | word2vec
```

When:

```yaml
method: hash_sketch
```

the current hash sketch logic should remain unchanged.

When:

```yaml
method: word2vec
```

the system should perform the following steps:

```text
1. Collect residual semantic token sequences from the train split.
2. Train a Word2Vec model only on the train split.
3. Save the Word2Vec model, vocabulary, and configuration.
4. Load the same train-only Word2Vec model during train / validation / test transformation.
5. Convert each event residual semantic token sequence into a fixed-dimensional vector.
6. Replace the original hash sketch vector with this Word2Vec-based event vector.
7. Feed the vector into the SSM / SSPM model.
```

---

## 5. Data Leakage Constraint

Word2Vec must follow a strict train-only policy:

```text
1. Only the train split can be used to train Word2Vec.
2. Validation and test splits can only be transformed.
3. Validation and test tokens must not be used to update the vocabulary.
4. Validation and test tokens must not be used to continue Word2Vec training.
5. OOV tokens must be handled explicitly.
```

The following is forbidden:

```text
Training Word2Vec on train + validation + test together.
```

Otherwise, the embedding model may see attack tokens or rare test behaviors in advance, causing semantic leakage.

---

## 6. Corpus Construction

Each event residual semantic token sequence should be treated as one Word2Vec sentence.

Example:

```text
process scheduler_service cron fork process scheduler_service cron
```

should be converted to:

```python
["process", "scheduler_service", "cron", "fork", "process", "scheduler_service", "cron"]
```

Another example:

```text
process scheduler_service cron close file
```

should be converted to:

```python
["process", "scheduler_service", "cron", "close", "file"]
```

The final training corpus should have the following format:

```python
corpus = [
    ["process", "scheduler_service", "cron", "fork", "process", "scheduler_service", "cron"],
    ["process", "scheduler_service", "cron", "close", "file"],
    ...
]
```

---

## 7. Word2Vec Configuration

Add the following configuration items:

```yaml
semantic_embedding:
  method: word2vec

  word2vec:
    vector_size: 32
    window: 3
    min_count: 1
    sg: 1
    negative: 5
    epochs: 10
    workers: 4
    seed: 0
    normalize: true
    pooling: mean
    oov_policy: unk
    exact_ip_policy: keep
    model_path: outputs/models/residual_word2vec.model
```

Recommended settings:

```text
vector_size:
  Should match the original hash sketch output dimension or the SSM input dimension, such as 32 or 64.

window:
  Residual semantic token sequences are short. A window size of 3 or 5 is recommended.

min_count:
  Use 1 by default, because low-frequency security tokens may still be important.

sg:
  Use skip-gram, i.e., sg=1, which is more suitable for rare tokens.

negative:
  Use 5 by default.

epochs:
  Use 10 to 20. Tune based on loss and nearest-neighbor quality.

normalize:
  Apply L2 normalization to the final event vector.
```

---

## 8. Event Vector Generation

For each event, given residual tokens:

```python
tokens = ["process", "scheduler_service", "cron", "fork", "file"]
```

the Word2Vec event vector should be generated as:

```python
vecs = [model.wv[token] for token in tokens]
event_vec = mean(vecs)
event_vec = l2_normalize(event_vec)
```

The baseline pooling strategy should be:

```text
pooling = mean
```

A later optional extension can support:

```text
pooling = weighted_mean
```

Potential token weighting strategy:

```text
node type tokens:
  lower weight

coarse label tokens:
  medium weight

detail tokens:
  medium or high weight

action tokens:
  higher weight
```

The first implementation should use simple mean pooling to keep the logic stable and easy to debug.

---

## 9. OOV Handling

Validation and test splits may contain tokens that are unseen in the train split, such as:

```text
new command detail
new file detail
new exact IP
new action / relation combination
```

The implementation must support OOV handling:

```yaml
oov_policy: unk | zero | hash_fallback
```

The recommended default is:

```text
oov_policy = unk
```

Implementation requirements:

```text
1. Add an <UNK> token to the training corpus.
2. Map unseen validation / test tokens to <UNK>.
3. Report oov_count and oov_ratio.
4. Do not extend the Word2Vec vocabulary during validation or test.
```

The following is not recommended:

```text
1. Randomly initializing OOV tokens during test.
2. Updating Word2Vec during validation or test.
3. Crashing when an unseen token appears.
```

---

## 10. Exact IP Token Policy

If residual semantic tokens contain exact IP identities, for example:

```text
net_label ip_public_or_external net_identity 208_75_170_1
```

Word2Vec can learn this token, but there are risks:

```text
1. The model may memorize fixed attack IPs.
2. It may become an implicit IP blacklist.
3. Generalization may drop when the attacker changes the IP.
4. New benign public IPs may become OOV.
5. The vocabulary size may increase.
6. The model may overfit to DARPA experimental topology.
```

Therefore, this behavior should be configurable:

```yaml
semantic_embedding:
  word2vec:
    exact_ip_policy: keep | scope_only | hash_identity
```

Recommended main setting:

```text
exact_ip_policy = keep
```

But the experiments should include ablations:

```text
scope_only:
  Keep only ip_scope and remove exact IP.

exact_ip:
  Keep exact IP token.

hash_identity:
  Hash the exact IP into buckets instead of using the raw IP token.
```

The NLL semantic module should always use:

```text
ip_scope + port_bucket
```

Exact IP must only be used as a residual identity channel, not as a malicious rule.

---

## 11. Relationship with NLL Semantic

Word2Vec does not replace NLL.

Keep the NLL module unchanged:

```text
NLL semantic:
  train-only conditional frequency tables;
  e.g., P(action | src_role), P(dst_role | src_role, action), P(relation | src_role, dst_role).

Residual semantic:
  replace the current hash sketch with Word2Vec embedding.
```

The following is not allowed:

```text
1. Replacing NLL probability estimation with Word2Vec.
2. Training NLL or Word2Vec with validation / test data.
3. Using NLL scores as Word2Vec training tokens.
```

---

## 12. Integration with SSM / SSPM

Original pipeline:

```text
hash_tokens
-> hash sketch vector
-> event semantic feature
-> SSM / SSPM
```

New pipeline:

```text
residual_tokens
-> Word2Vec token vectors
-> pooling
-> residual_word2vec_vector
-> event semantic feature
-> SSM / SSPM
```

Recommended event input:

```text
u_t = [
  semantic_nll_score,
  residual_word2vec_vector,
  action_feature,
  relation_feature,
  optional_structural_feature
]
```

If the original hash sketch vector dimension is `D_hash`, then the Word2Vec event vector dimension should preferably be:

```text
D_word2vec = D_hash
```

This reduces downstream model changes.

---

## 13. Training and Deployment Workflow

Recommended workflow:

```text
Step 1:
  Read online events from the train split.

Step 2:
  Construct residual semantic token sequences for each event.

Step 3:
  Train Word2Vec using train token sequences only.

Step 4:
  Save:
    residual_word2vec.model
    vocab.json
    config.yaml
    train_oov_policy.json

Step 5:
  Generate residual_word2vec_vector for train / validation / test events.
  Validation and test can only transform, not fit.

Step 6:
  Replace the original hash sketch vector.

Step 7:
  Feed the vector into the SSM / SSPM online model.

Step 8:
  Output audit statistics.
```

---

## 14. Suggested New Modules

Add or refactor the following modules:

```text
build_residual_word2vec.py
embed_residual_word2vec.py
semantic_embedder.py
```

### 14.1 build_residual_word2vec.py

Responsibilities:

```text
1. Read train residual semantic token sequences.
2. Build the Word2Vec corpus.
3. Train Word2Vec.
4. Save the model and vocabulary.
5. Output training logs.
```

### 14.2 embed_residual_word2vec.py

Responsibilities:

```text
1. Load the train-only Word2Vec model.
2. Read train / validation / test residual token sequences.
3. Convert each event into a fixed-dimensional vector.
4. Handle OOV tokens.
5. Save event embeddings or feed them directly into SSM.
```

### 14.3 semantic_embedder.py

Provide a unified interface:

```python
class SemanticEmbedder:
    def fit(self, token_sequences):
        pass

    def transform(self, token_sequences):
        pass

    def transform_one(self, tokens):
        pass

    def save(self, path):
        pass

    def load(self, path):
        pass
```

Implement two versions:

```text
HashSketchEmbedder
Word2VecEmbedder
```

This keeps the experiment switchable by configuration.

---

## 15. Audit Output Requirements

After training and embedding generation, output:

```text
1. vocab_size
2. train_token_count
3. train_sentence_count
4. val_oov_count
5. val_oov_ratio
6. test_oov_count
7. test_oov_ratio
8. vector_norm_mean
9. vector_norm_std
10. empty_token_sequence_count
11. nearest_neighbors_examples
```

Recommended nearest-neighbor query examples:

```text
cron
scheduler_service
firefox
browser
imapd
mail_service
ip_public_or_external
```

These examples are used to verify whether the learned embedding space is reasonable.

---

## 16. Acceptance Criteria

The implementation is complete when:

```text
1. semantic_embedding.method supports both hash_sketch and word2vec.
2. Word2Vec is trained only on the train split.
3. Validation and test data are never used for fit.
4. Each event residual token sequence can be converted into a fixed-dimensional vector.
5. Vector dimension is configurable and compatible with the SSM / SSPM input.
6. OOV tokens are handled without runtime failure.
7. OOV ratio, vocabulary size, and vector norm statistics are reported.
8. The original NLL semantic logic remains unchanged.
9. The original online event processing order is preserved.
10. The hash sketch baseline remains available for ablation.
11. Word2Vec model, vocabulary, and configuration are saved for reproducibility.
12. exact_ip_policy ablation is supported.
```

---

## 17. Experimental Comparisons

At least the following variants should be retained:

```text
A. Hash sketch residual semantic
B. Word2Vec residual semantic
C. Word2Vec without exact IP
D. Word2Vec with exact IP
E. Word2Vec with hashed IP identity
```

Evaluation focus:

```text
1. event-level TP / FP
2. node-pool alert quality
3. OOV ratio
4. false positive reduction
5. cross-dataset generalization
6. attack IP overfitting
7. runtime and memory overhead
```

---

## 18. Final Summary

This modification requires:

```text
Replace the current hash sketch based residual semantic embedding with a train-only Word2Vec based semantic embedding.

Each event already has a residual semantic token sequence, such as:
  process scheduler_service cron fork process scheduler_service cron

The new module should train Word2Vec on train split token sequences only, then convert each event token sequence into a fixed-dimensional normalized vector by pooling token embeddings. This vector replaces the previous hash sketch vector and is used as the semantic label input to the SSM / SSPM model.

The NLL semantic module remains unchanged. Validation and test data must not be used to train or update the Word2Vec model. OOV tokens must be handled explicitly. The original hash sketch method must remain available as a baseline.
```

One-sentence summary:

```text
Word2Vec does not replace NLL or SSM. It only replaces the hash sketch representation of residual semantic tokens, changing the residual semantic input from random hash compression into a learned co-occurrence embedding.
```