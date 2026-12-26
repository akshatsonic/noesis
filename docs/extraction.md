# Sentence extraction

Sentence extraction proposes ontology claims with verbatim evidence and chunk character offsets. Validated proposals at or above the tenant confidence threshold publish automatically; lower confidence proposals require administrator review. The default threshold is 0.90 and can be changed on Ontology mappings. Automatic approvals record their confidence, threshold, and time with System as the actor. Confidence is a model estimate, not a calibrated probability. Undeclared properties, invalid RDF object kinds, unsupported entity names, and nonmatching evidence spans fail extraction without storing partial results.

The default provider is local Ollama, model `gemma2:2b`. Install it with `ollama pull gemma2:2b` before requesting extraction.

| Variable | Default |
| --- | --- |
| `NOESIS_EXTRACTION_PROVIDER` | `ollama` |
| `NOESIS_EXTRACTION_MODEL` | `gemma2:2b` |
| `NOESIS_EXTRACTION_BASE_URL` | `http://127.0.0.1:11434` for Ollama; `https://api.openai.com/v1` otherwise |
| `NOESIS_EXTRACTION_API_KEY` | Required for OpenAI compatible providers |

Only Ollama on a numeric loopback address is exempt from tenant destination approval. Other destinations require the exact endpoint URL configured as `NOESIS_LANGUAGE_URL` and approved by the tenant administrator. By default the approval destination tracks the extraction base URL and provider: `/api/chat` for Ollama or `/chat/completions` otherwise. Redirects and cloud-forwarded model names (`:cloud`) are rejected. Use a locally installed model with local Ollama. Extraction is requested explicitly by the calling ingestion or review action; importing the service does not enable automatic extraction.

The service uses [Ollama chat](https://docs.ollama.com/api/chat) with a [structured JSON schema](https://docs.ollama.com/capabilities/structured-outputs). Remote providers must support strict JSON schema response formats. Each chunk is limited to 12000 characters and a call to 200 chunks. Entity names stay source scoped until explicitly linked. Domain and range are supplied as model context; this remains vocabulary-guided extraction rather than OWL reasoning. Source text is treated as untrusted data; extraction has no tools and executes no source code.

Model output can be semantically wrong even when structurally valid. Review the exact quote before acceptance. Negative assertions and claims requiring inference are intentionally excluded.

If a model miscounts character offsets, Noesis calculates them from a unique verbatim match in the source chunk. Invented or paraphrased quotes are rejected. Repeated quotes require correct offsets so Noesis does not guess which occurrence supports a claim.

If a model adds a single final period to an otherwise identical whole source chunk, Noesis uses the original source text and its actual offsets. This exception does not change words, discard question marks, or normalize arbitrary punctuation.

Each chunk receives up to 12000 characters of its document as background context, plus at most 20 relevant effective claims from the same tenant within a 4000-character budget. Rejected, suppressed, unresolved and conflicting claims are excluded. Context can clarify types and references but cannot replace the chunk's verbatim evidence or automatically merge entity identities. CLI `--append --source-id ...` creates a combined source revision and re-extracts its lines when `--extract` is set. Separate new notes no longer share the implicit `cli:notes` identity.

Changing the threshold and processing pending mappings preserves existing human approvals and rejections. A threshold of 1.0 still automatically publishes confidence 1.0. Existing source/ontology checks and correction rules apply to automatic approvals.
