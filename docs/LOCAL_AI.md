# Optional local style suggestions

Run `python server.py` for the default deterministic store. No model installation is needed. The optional feature can propose a frame shape when one style adjective is unclear.

## Start with an existing model

1. Choose a local model already listed by `ollama list`. The store never installs or pulls weights.
2. For local-only operation, set `OLLAMA_NO_CLOUD=1` in the environment of the **Ollama service**, then restart it. Keep it on the same machine as the Python server. Verify its local-only setting as described in the [Ollama FAQ](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features).
3. From the project directory run `python server.py --ollama <model>`, replacing the placeholder with the installed name and optional tag. For example, run `python server.py --ollama gemma3:1b` if that model is present.
4. Open [the local store](http://127.0.0.1:8000/) and try a request below. A cold model may need to be warmed up separately.

## Try it

| Request | Expected behaviour |
| --- | --- |
| Boxy black frames under ₹2,000 in Pune by Friday | A possible suggestion is “square black frames under ₹2,000 in Pune by Friday”. Review and submit the wording to check availability. |
| Rounded metal glasses under ₹1,500 | The model can suggest a single shape such as round or oval. |
| Black rectangle frames for Pune | Deterministic parsing handles the request without inference. |
| Boxy frames with my prescription | Skip inference and clarify through the regular form. |
| Boxy red or black frames | Multiple ambiguities remain, so the user needs to clarify. |

## Limits and privacy

- The adapter accepts one adjective from a short list in `eyewear/chat_model.py`. Only that word, the configured model identifier and fixed instructions with eight shape choices go to the [Ollama chat API](https://docs.ollama.com/api/chat). It never forwards the full prompt, customer profile, contact details, price limit, city, prescription, catalog or conversation history.
- The single POST targets `http://127.0.0.1:11434/api/chat`. Proxy settings and redirects are disabled. Cloud-labelled model names and arbitrary URLs are rejected. A trusted local daemon is still required. The store cannot inspect the daemon's actual configuration.
- The model returns a proposed shape or declines. Python replaces only the ambiguous adjective and re-parses the entire request using `suggest_rephrase`. Every previously extracted constraint must survive. A suggestion has no authority to select a SKU, set a price, change the profile, reserve inventory or place an order.
- Review the suggestion before submitting. A fresh request still runs all fit, lens, budget, inventory and delivery checks. The optional endpoint returns only a suggestion string or null.
- A two-second socket timeout, a 32-token generation limit, a 4 KiB response cap and no retries bound ordinary failures. If the service is offline, slow or returns invalid output, the regular clarification flow remains available.

Run `python -m unittest tests.test_chat_model -v` to check the mocked transport, privacy limits and errors without a model or network connection.
